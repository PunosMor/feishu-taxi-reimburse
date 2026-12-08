#!/usr/bin/env python3
"""扫描高德打车发票文件夹：分类、校验、生成填表清单（manifest）。

用法:
    python3 gaode_invoice_scan.py <文件夹路径> [--classify] [--manifest <输出.json>]

- 不带 --classify：只扫描校验，不移动文件
- --classify：把文件归入 发票pdf/ 发票xml/ 发票ofd/ 行程单pdf 四个子文件夹
- --manifest：把解析结果写成 JSON，供后续填表使用

为什么以 XML 为准：数电发票的 XML 是结构化权威数据；PDF 只是渲染件，
多页发票经 pdftotext 提取时文本会乱序，容易抓错数字。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

FILE_RE = re.compile(r'【(?P<provider>.+?)-(?P<amount>[\d.]+)元-(?P<trips>\d+)个行程】高德打车(?P<kind>电子发票|电子行程单)')

CATEGORIES = {  # 子文件夹名 -> 判断函数
    '发票pdf':  lambda f: f.endswith('发票.pdf'),
    '发票xml':  lambda f: f.endswith('发票.xml'),
    '发票ofd':  lambda f: f.endswith('发票.ofd'),
    '行程单pdf': lambda f: f.endswith('行程单.pdf'),
}


def norm_date(s):
    """行程日期在各服务商 XML 里格式不一：2026-07-03 / 2026年08月05日 / 20260713221649。"""
    s = (s or '').strip()
    for pat in (r'(\d{4})-(\d{2})-(\d{2})', r'(\d{4})年(\d{2})月(\d{2})日', r'(\d{4})(\d{2})(\d{2})'):
        m = re.match(pat, s)
        if m:
            return f'{m.group(1)}-{m.group(2)}-{m.group(3)}'
    return s


def scan(folder, classify):
    files = [f for f in sorted(os.listdir(folder)) if os.path.isfile(os.path.join(folder, f))]
    # 已分类过的文件夹：从子目录收集
    for cat in CATEGORIES:
        sub = os.path.join(folder, cat)
        if os.path.isdir(sub):
            files += [os.path.join(cat, f) for f in sorted(os.listdir(sub))]

    groups = defaultdict(dict)  # 票组key(服务商-金额-行程数) -> {kind: relpath}
    # 注意：同一服务商可能有多张发票（金额/行程数不同），归组键必须含金额和行程数，
    # 否则同服务商的票会互相覆盖、静默丢票（v1.1.1 修复）。
    unmatched = []
    for f in files:
        base = os.path.basename(f)
        m = FILE_RE.match(base)
        if not m:
            unmatched.append(f)
            continue
        gkey = f"{m.group('provider')}-{m.group('amount')}元-{m.group('trips')}个行程"
        groups[gkey][m.group('kind') + os.path.splitext(base)[1]] = f

    if classify:
        for rel in files:
            base = os.path.basename(rel)
            for cat, pred in CATEGORIES.items():
                if pred(base):
                    dst_dir = os.path.join(folder, cat)
                    os.makedirs(dst_dir, exist_ok=True)
                    src = os.path.join(folder, rel)
                    dst = os.path.join(dst_dir, base)
                    if os.path.abspath(src) != os.path.abspath(dst):
                        os.replace(src, dst)
                    break
        return None

    report = {'folder': folder, 'problems': [], 'invoices': []}

    # 校验 1：PDF md5 查重
    seen_md5 = {}
    # 校验 2：发票号查重
    seen_inv = defaultdict(list)

    xml_providers = {p for p, g in groups.items() if '电子发票.xml' in g}
    for cat, pred in CATEGORIES.items():
        have = {p for p, g in groups.items() if any(pred(k) for k in [f'{kk}' for kk in g])}
        # 用文件名后缀判断
        have = set()
        for p, g in groups.items():
            for key in g:
                if pred(key):
                    have.add(p)
        missing = xml_providers - have
        for p in sorted(missing):
            report['problems'].append(f'缺{cat}: {p}')

    for gkey in sorted(groups):
        g = groups[gkey]
        provider = gkey.rsplit('-', 2)[0]  # gkey = 服务商-金额元-N个行程；rsplit 只剥掉后两段，服务商名含 '-' 也安全
        xml_rel = g.get('电子发票.xml')
        pdf_rel = g.get('电子发票.pdf')
        entry = {'provider': provider}
        if pdf_rel:
            data = open(os.path.join(folder, pdf_rel), 'rb').read()
            h = hashlib.md5(data).hexdigest()
            if h in seen_md5:
                report['problems'].append(f'PDF重复: {provider} 与 {seen_md5[h]} 内容相同')
            seen_md5[h] = provider
            entry['pdf_path'] = os.path.join(folder, pdf_rel)
        if not xml_rel:
            report['problems'].append(f'缺XML无法提取数据: {provider}')
            report['invoices'].append(entry)
            continue
        root = ET.parse(os.path.join(folder, xml_rel)).getroot()
        amt = float(root.findtext('.//BasicInformation/TotalTax-includedAmount'))
        inv_no = root.findtext('.//TaxSupervisionInfo/InvoiceNumber')
        issue = norm_date(root.findtext('.//TaxSupervisionInfo/IssueTime'))
        trips = root.findall('.//PassengerTransportation')
        dates = sorted(norm_date(t.findtext('TravelDate', '')) for t in trips)
        travelers = sorted({t.findtext('Traveler', '') for t in trips})
        seen_inv[inv_no].append(provider)

        fname_m = FILE_RE.match(os.path.basename(xml_rel))
        if abs(amt - float(fname_m.group('amount'))) >= 0.005:
            report['problems'].append(f'金额不符: {provider} 文件名{fname_m.group("amount")} XML实际{amt}')
        # 行程数为 0 的票也存在（如高德平台"代订车服务费"发票没有行程明细），日期范围留空
        if not dates:
            drange = ''
        elif dates[0] == dates[-1]:
            drange = dates[0]
        else:
            drange = f'{dates[0]}~{dates[-1]}'
        # 行程数以文件名标注为准（平台票 XML 不含行程明细）；XML 明明细与文件名不符时提示但不阻断
        trip_count = len(trips) if trips else int(fname_m.group('trips'))
        if len(trips) != int(fname_m.group('trips')) and len(trips) > 0:
            report['problems'].append(f'行程数差异: {provider} 文件名{fname_m.group("trips")}程 XML明细{len(trips)}条')
        remark = f'{provider}{trip_count}程' + (f'（{drange}）' if drange else '') + f'；发票号{inv_no}'
        entry.update({
            'amount': amt,
            'invoice_no': inv_no,
            'issue_date': issue,
            'trip_count': trip_count,
            'trip_range': drange,
            'travelers': travelers,
            'remark': remark,
            'date_ts': int(datetime.datetime(*map(int, issue.split('-'))).timestamp()) * 1000,
        })
        report['invoices'].append(entry)

    for inv, ps in seen_inv.items():
        if len(ps) > 1:
            report['problems'].append(f'发票号重复: {inv} 出现在 {ps}')

    report['total'] = round(sum(i.get('amount', 0) for i in report['invoices']), 2)
    report['trip_total'] = sum(i.get('trip_count', 0) for i in report['invoices'])
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('folder')
    ap.add_argument('--classify', action='store_true')
    ap.add_argument('--manifest')
    args = ap.parse_args()

    if args.classify:
        scan(args.folder, True)
        print('已分类到 发票pdf/ 发票xml/ 发票ofd/ 行程单pdf/')
        return

    report = scan(args.folder, False)
    print(f"文件夹: {report['folder']}")
    print(f"发票 {len(report['invoices'])} 张, 行程 {report['trip_total']} 个, 合计 ¥{report['total']:.2f}")
    for i in report['invoices']:
        print(f"  {i['provider']:<10} ¥{i.get('amount', 0):>7.2f}  {i.get('remark', '(数据缺失)')}")
    if report['problems']:
        print('问题:')
        for p in report['problems']:
            print('  ⚠ ' + p)
    else:
        print('校验: 全部通过（无重复/无遗漏/金额一致）')
    if args.manifest:
        with open(args.manifest, 'w') as fp:
            json.dump(report, fp, ensure_ascii=False, indent=1)
        print(f'manifest 已写入 {args.manifest}')


if __name__ == '__main__':
    main()
