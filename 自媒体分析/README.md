# 自媒体笔记采集与分析

## 已接通的数据来源

- **Bluesky 公开帐号**。通过官方 `app.bsky.feed.getAuthorFeed` 采集指定账号的公开原创帖。保存原帖 URL、该页 API URL、UTC 观测时间及接口提供的点赞、回复、转发数。未提供的浏览量和收藏量保留空值。 [官方 HTTP API 参考](https://endpoints.bsky.app/)
- **小红书、抖音和其他渠道**。可导入本人有权使用的后台数据或经核实的公开观测 CSV。小红书聚光的「热门笔记」支持查看笔记来源、点赞、收藏和评论。抖音官方视频数据接口需授权和开通对应权限。目前项目已支持文件导入，平台直连和凭真实国内平台数据验收待完成。 [小红书官方说明](https://school.xiaohongshu.com/helper/detail/1987?jumpFrom=school) · [抖音开放平台](https://open.douyin.com/platform/resource/docs/openapi/video-management/douyin/search-video/video-data/)

## 运行

使用现有 Python 3.12，在本目录执行。脚本使用标准库，输出一个新的 JSON 文件。

```powershell
python -X utf8 -B .\notes.py --bluesky bsky.app --limit 40 --output .\bluesky_run.json
python -X utf8 -B .\notes.py --csv .\observations.csv --metric saves --output .\platform_run.json
python -X utf8 -B -m unittest -v test_notes
```

CSV 必需表头为 `platform,post_id,author,format,title,published_at,observed_at,post_url,source_url,source_kind`。可追加 `likes,comments,shares,saves,views,tags`。时间使用带偏移的 ISO 8601 格式，计数使用非负整数或空值，标签用分号隔开。`source_kind` 支持 `authorized_export`、`public_observation`、`simulated`。模拟行仅保留在观测部分。导入文件的真实性由数据提供方核实。

## 分析与文案

对同一来源类型、平台、作者、内容形式、观测日和发布年龄区间分别比较。相同原帖和来源类型保留最新观测，同一观测时刻的冲突数据会报错。每组输出中位数、有效与缺失样本数。有效样本达到 5 条时，取点赞等选定指标前四分之一的边界值，只有该值高于组内中位数才输出高互动笔记。并列边界均纳入。比较组内高互动笔记与其余笔记的标签出现比例，只在高互动组有至少 2 个独立样本且比例更高时生成标签规律、选题和文案开头。规律适用范围为已采样的同组笔记。

后续用 Dify 调用 LLM 生成完整文案时，可将 `analysis[].high_notes`、`analysis[].patterns`、对应观测摘要和用户目标作为输入。输出包含选题、适用对象、依据链接、待验证假设和原创文案。标签证据不足时保留说明，并请求增加样本或提供目标领域。

## 真实验收快照

本轮 [特征分析快照](bluesky_2026-12-12_features.json) 来自再次调用官方 API。40 条原创帖、9 个分组、7 条组内高互动帖。较旧图文组出现两条描述性差异，数字切入在高互动组为 2/3、组内其余为 3/7，较长摘要分别为 3/3 与 5/7。样本仅适合形成账号内的同题标题实验，摘要长度按已保存摘录计算。

## 小红书与抖音授权导入

使用 “python -X utf8 -B .\notes.py --export 授权数据.csv --mapping 列映射.json --output 输出.json”，也支持 XLSX。映射文件需要 platform（xiaohongshu 或 douyin）、authorization_reference、source_url、observed_at，以及 columns 对象，键为程序字段，值为导出表中的准确列名。必填映射为 post_id、author、format、published_at 和 post_url。支持 title、observed_at、source_url 与互动指标等列。列名和表头位置按实际导出版本填写。填写可追溯的授权备注，不要填写账户口令。

导入自动记录文件 SHA-256，验证平台链接并保留缺失。XLSX 中长 ID 请保存为文本。按中国标准时间解释无时区的发布时间，也可使用带偏移时间。若要通过统一入口调用，保存通过校验的 JSON 到本目录下的 授权数据/xiaohongshu.json 或 授权数据/douyin.json。真实后台样本仍待提供。

[Bluesky 官方账号样本](bluesky_2026-12-12.json)来自实际公开采集，含 40 条观测和 9 个分组。两组产生 7 条样本内高互动笔记，当前数据没有达到标签规律阈值。该样本用于验证流程，结论适用范围是此账号与采样窗口。
