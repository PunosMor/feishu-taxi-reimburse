---
name: feishu-taxi-reimburse
version: 1.0.0
description: 把高德打车/网约车发票文件夹（发票pdf/xml/ofd + 行程单pdf 四件套）分类整理、校验防重后写入飞书多维表格报销单，并把发票 PDF 挂为记录附件，最后回读核验合计金额。当用户提到"报销"、"打车发票"、"高德打车"、"网约车发票"、"填报销表"、"把发票填进表格"、"报销单"、"费用报销"、"对发票文件夹分类"时务必使用此 skill，哪怕用户只丢来一个发票文件夹路径、没明确说要填表。
---

# 飞书打车报销填表

把一文件夹的高德打车发票变成飞书多维表格里带附件的报销记录。

## 前置条件

- `lark-cli` 已安装且用户身份已登录（`lark-cli auth status` 的 `tokenStatus: valid`）。
- 读记录需要 `base:record:retrieve` 权限，而 `--domain all` 登录**不包含**它。如果拉记录报 99991679 权限错误，重新登录补权：
  ```bash
  SCOPES=$(lark-cli auth status | python3 -c "import json,sys; s=set(json.load(sys.stdin).get('scope','').split()); s.update(['base:record:retrieve','bitable:app:readonly','bitable:app']); print(' '.join(sorted(s)))")
  lark-cli auth login --scope "$SCOPES" --json   # 后台运行，把 verification_uri_complete 给用户授权
  ```

## 流程

### 1. 拿到发票文件夹路径和目标表格链接

两个都必须问用户要（不要猜）：
- 发票文件夹：如 `~/Desktop/报销发票/1`
- 目标多维表格链接：从 URL 解析 `app_token`（`/base/xxx`）和 `table`（`table=xxx` 参数）

### 2. 分类 + 校验（用 bundled 脚本，不要手写解析逻辑）

```bash
python3 <skill目录>/scripts/gaode_invoice_scan.py <文件夹> --classify     # 归入四个子文件夹
python3 <skill目录>/scripts/gaode_invoice_scan.py <文件夹> --manifest /tmp/manifest.json
```

脚本以 **发票 XML（数电发票结构化数据）为权威来源**：金额、开票日期、发票号、行程数、行程日期范围都从这里取。PDF 只是渲染件，多页发票用 pdftotext 提取会文本乱序，容易抓错数——所以不要解析 PDF 取数。

把校验结果（张数、行程数、合计金额、问题列表）报告给用户。**有问题先停下来跟用户确认，不要带着问题填表。** 如果当前环境无法询问用户（自动化/无交互场景），按最安全的方式处理并完整记录：重复发票只入账一次（保留命名规范的那份）；文件名金额与 XML 不符时以 XML 为准；在最终报告里逐条说明发现了什么、怎么处理的。

### 操作发票文件的注意事项

中文文件名在 macOS 上可能是 NFD 编码，shell 里用中文开头的 glob（如 `桔子出行*`）会匹配失败。稳妥做法：用 Python `os.listdir` 遍历后按子串匹配，或用 `*` 开头的通配（如 `*发票.pdf`），或以 `ls ./【关键词*】` 定位。

### 3. 确认填表口径

先读目标表的字段（`GET /open-apis/bitable/v1/apps/{app}/tables/{table}/fields`），再跟用户确认这几个字段的取值（不同期会变，别硬编码）：
- 报销摘要（如"授课通勤"）
- 报销科目（打车类通常是"打车"）
- 报销人（应等于发票 XML 里的出行人）
- 费用所属期数（如"第7期"）
- 报销日期：默认用**开票日期**（manifest 里的 `date_ts`，毫秒时间戳直接可用）
- 备注：用 manifest 里的 `remark`（服务商+行程数+日期范围+发票号，方便日后对账）

**非打车的发票**（如 `dzfp_票号_销售方_日期.pdf` 这种税务命名的单张 PDF）：没有 XML 可取数，用 pdftotext 提取文本，提取不出就用 sips 转图片后读图识别。报销科目按发票品名定（如空调挡风板 → 办公用品），拿不准就问用户。**办公用品类的备注必须写明品名**，格式：品名+数量；销售方；发票号（如"空调挡风板1支；某某商贸公司；发票号…"）。

如果表里已有同类记录，可以参考已有记录的取值，但仍需用户确认。

### 4. 批量创建记录

```bash
lark-cli api POST /open-apis/bitable/v1/apps/{app}/tables/{table}/records/batch_create \
  --data '{"records":[{"fields":{...}}, ...]}'
```

注意 `--data` 只接受 JSON 字符串，不支持 `@文件` 引用；内容长的话用 `--data "$(cat file.json)"`。

### 5. 逐条上传发票 PDF 附件

```bash
cd <发票pdf所在目录>   # 必须！见下
lark-cli base +record-upload-attachment --base-token {app} --table-id {table} \
  --record-id {rec} --field-id 相关单据 --file ./发票文件名.pdf
```

**关键坑：lark-cli 的 `--file`/`--output` 只接受当前目录内的相对路径**，绝对路径直接报 "unsafe file path"。所以必须先 `cd` 到发票目录，再用 `./文件名`。

### 6. 核验并向用户交账

重新拉一遍全部记录，向用户报告：
- 记录条数 = 发票张数
- 每条都有附件
- 表内金额合计 = 发票合计（用 `echo "..." | bc` 算给用户看）
- 附表格链接

## 原则

- **只读源、写副本**：从不修改用户的源表格；写入目标必须是用户自己的表。
- **附件默认只挂发票 PDF**。行程单/ofd/xml 要不要挂，问用户。
- **删除类操作**（清表、筛掉某些行）先报数量再动手。
