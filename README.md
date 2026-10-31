# feishu-taxi-reimburse

飞书打车报销填表 skill（适用于 Kimi Code / Claude Code 等支持 skills 的 AI 编码助手）。

把一文件夹的高德打车发票（发票 pdf/xml/ofd + 行程单 pdf 四件套）自动完成：

1. **分类整理** — 按 发票pdf / 发票xml / 发票ofd / 行程单pdf 归档
2. **校验防重** — PDF 查重（md5）、发票号查重、文件名金额 ↔ XML ↔ PDF 票面三方比对
3. **写入多维表格** — 以数电发票 XML 结构化数据为权威来源，批量创建报销记录
4. **挂载附件** — 发票 PDF 逐条上传到记录的附件字段；一条记录多份附件时用 file_token 合并挂载
5. **回读核验** — 重新拉取全表，核对条数、附件、合计金额

发票套在 `高德打车电子发票-N/` 这类子文件夹里也能处理（先查重打平再分类）。

也兼容单张税务命名发票（`dzfp_票号_销售方_日期.pdf`）：办公用品类按品名定科目；客运服务费票（如曹操出行/优行科技）按打车处理，可搭配服务商行程单作第二附件。

## 依赖

- [lark-cli](https://www.npmjs.com/)（飞书 CLI），已登录用户身份
- python3（标准库，无第三方依赖）
- pdftotext（可选，用于 PDF 票面复核；macOS: `brew install poppler`）

## 安装

把整个 `feishu-taxi-reimburse` 目录放到你的 skills 目录（如 `~/.agents/skills/`），之后对 AI 助手说：

> 帮我把桌面报销发票/3 里的发票填进这张表：<多维表格链接>

即可触发。

## 目录结构

```
feishu-taxi-reimburse/
├── SKILL.md                        # 流程指令（触发描述、步骤、坑位记录）
├── scripts/
│   └── gaode_invoice_scan.py       # 扫描/分类/校验/生成填表清单
└── evals/
    └── evals.json                  # 测试用例（已脱敏）
```

## 注意

- 读取记录需要 `base:record:retrieve` 权限，补权方法见 SKILL.md「前置条件」
- 附件上传必须用相对路径（lark-cli 限制），流程里已处理
- 多页发票的 pdftotext 文本会乱序，取数一律以 XML 为准

## 版本与发布

版本号记录在 `SKILL.md` frontmatter（`version` 字段）和 `CHANGELOG.md`。改动后的发布节奏：

```bash
# 1. 修改代码/文档
# 2. 在 CHANGELOG.md 追加新版本条目，同步 SKILL.md 的 version
git add -A && git commit -m "..."
git tag -a vX.Y.Z -m "..."
git push && git push origin vX.Y.Z
```
