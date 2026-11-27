# jd_AutoComment

## 鸣谢

感谢[qiu-lzsnmb](https://github.com/qiu-lzsnmb)大佬的脚本和[Zhang Jiale](https://github.com/2274900)大佬的评论爬虫

源库链接：[自动评价](https://github.com/qiu-lzsnmb/jd_lzsnmb)
[评论爬虫](https://github.com/2274900/JD_comment_spider)

### 本脚本只是对以上两位的结合以及魔改，用于解决评论文不对题的问题。经测试，本脚本能初步解决这一问题

## 思路

由爬虫先行对商品的既有评价进行爬取，在此基础上进行自己的评价

## 用法

需要 Python 3.10 或更新版本。

### 安装依赖

```bash
python3 -m pip install -r requirements.txt
```

### 配置

把 `config.yml` 复制为 `config.user.yml`，在 [京东评价中心](https://club.jd.com/myJdcomments/myJdcomment.action) 登录后，从浏览器网络面板复制请求使用的 Cookie，填入 `user.cookie`。

```yaml
user:
  cookie: 'a=1; b=2; c=3'
  api_key: ''
  comment_with_image: true
```

- 程序优先读取当前目录的 `config.user.yml`，也支持直接使用 `config.yml`。
- `api_key` 可填 DeepSeek API Key。留空时使用内置文案。
- `comment_with_image` 控制普通评价的图片附件，默认开启。设为 `false` 时提交纯文字评价。

### 运行

```bash
python3 auto_comment_plus.py --dry-run
python3 auto_comment_plus.py
python3 auto_comment_plus.py --review
```

| 参数 | 行为 |
| --- | --- |
| `--dry-run` | 读取待处理订单并预览文案。跳过京东提交、图片下载和上传。已配置 DeepSeek API Key 时可调用 DeepSeek 生成预览文案。 |
| `--review` | 在普通评价和服务评价之外处理追评。默认关闭。 |
| `-lv`、`--log-level` | 设置日志等级，默认 `INFO`。 |
| `-o`、`--log-file` | 设置日志文件，默认追加到 `log.txt`。使用 `-o ''` 仅在终端查看日志。 |

提交超时或响应无法确认时，程序停止本轮并返回退出码 `1`。请先在京东评价中心核对该订单。执行完成后，京东仍显示待处理项目时也返回 `1`。

## 声明

本项目为Python学习交流的开源非营利项目，仅作为程序员之间相互学习交流之用。

严禁用于商业用途，禁止使用本项目进行任何盈利活动。

使用者请遵从相关政策。对一切非法使用所产生的后果，我们概不负责。

本项目对您如有困扰请联系我们删除。

## 证书

![AUR](https://img.shields.io/badge/license-MIT%20License%202.0-green.svg)
