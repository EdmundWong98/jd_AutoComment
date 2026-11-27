"""京东评价命令行入口。"""

import argparse
import logging
import random
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import requests
import yaml
from curl_cffi import requests as curl_requests

from jd_images import JDImages
from jd_orders import JD_ORIGIN, JDOrders, OrderPageError
from jd_orders import PENDING_COMMENTS, PENDING_FOLLOW_UPS, PENDING_SERVICE
from jd_submission import submit_product_comment
from jdspider import JDSpider

CONFIG_PATH = Path("config.yml")
USER_CONFIG_PATH = Path("config.user.yml")


@dataclass(frozen=True)
class Settings:
    cookie: str = field(repr=False)
    api_key: str = field(repr=False)
    comment_with_image: bool


@dataclass(frozen=True)
class Stage:
    label: str
    sort: int
    path: str
    delay: int


STAGES = (
    Stage(PENDING_COMMENTS, 0, "/myJdcomments/saveProductComment.action", 10),
    Stage(PENDING_FOLLOW_UPS, 3, "/afterComments/saveAfterCommentAndShowOrder.action", 10),
    Stage(PENDING_SERVICE, 4, "/myJdcomments/insertRestSurvey.action", 15),
)


def load_settings():
    path = USER_CONFIG_PATH if USER_CONFIG_PATH.exists() else CONFIG_PATH
    try:
        with path.open(encoding="utf-8") as file:
            config = yaml.safe_load(file)
    except (UnicodeError, yaml.YAMLError) as exc:
        raise ValueError(f"{path} 需要是 UTF-8 编码的有效 YAML 文件") from exc
    except OSError as exc:
        raise ValueError(f"无法读取 {path}（{exc.strerror}）") from exc

    user = config.get("user") if isinstance(config, dict) else None
    if not isinstance(user, dict):
        raise ValueError(f"{path} 缺少 user 配置")

    cookie = user.get("cookie")
    if not isinstance(cookie, str) or not cookie.strip() or cookie.strip() in ("''", '""'):
        raise ValueError(f"请在 {path} 的 user.cookie 填写有效的京东 Cookie")
    if "\r" in cookie.strip() or "\n" in cookie.strip():
        raise ValueError(f"{path} 的 user.cookie 需要放在同一行")

    api_key = user.get("api_key", "")
    if api_key is None:
        api_key = ""
    if not isinstance(api_key, str):
        raise ValueError(f"{path} 的 user.api_key 需要是字符串")

    comment_with_image = user.get("comment_with_image", True)
    if not isinstance(comment_with_image, bool):
        raise ValueError(f"{path} 的 user.comment_with_image 需要填写 true 或 false")

    return Settings(cookie.strip(), api_key.strip(), comment_with_image)


def _request_headers(cookie):
    account_headers = {
        "Cookie": cookie,
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36 Edg/136.0.0.0"
        ),
        "DNT": "1",
    }
    comment_headers = {
        "Cookie": cookie,
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/114.0.5735.110 Safari/537.36"
        ),
        "Connection": "keep-alive",
        "Cache-Control": "max-age=0",
        "X-Requested-With": "XMLHttpRequest",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-User": "?1",
        "Sec-Fetch-Dest": "empty",
        "Referer": f"{JD_ORIGIN}/",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    return account_headers, comment_headers


def run_workflow(settings, dry_run, review, logger):
    account_headers, comment_headers = _request_headers(settings.cookie.encode("utf-8"))
    with ExitStack() as stack:
        account_session = stack.enter_context(requests.Session())
        comment_session = stack.enter_context(curl_requests.Session())

        orders = JDOrders(account_session, account_headers, logger)
        spider = JDSpider(comment_session, account_headers["Cookie"], settings.api_key, logger)
        stack.callback(spider.close)
        images = None
        if dry_run:
            logger.info("预演模式跳过评价图片下载和上传")
        elif settings.comment_with_image:
            logger.info("普通评价图片上传已开启")
            image_session = stack.enter_context(requests.Session())
            images = JDImages(image_session, account_headers, logger)
        else:
            logger.info("普通评价图片上传已关闭（user.comment_with_image=false）")

        counts = orders.counts()
        for stage in STAGES:
            count = counts[stage.label]
            if not count:
                continue
            if stage.label == PENDING_FOLLOW_UPS and not review:
                logger.info("有 %s 个待追评订单，添加 --review 可处理", count)
                continue

            targets = orders.targets(stage.label, stage.sort, count)
            logger.info("「%s」页面计数 %s，识别到 %s 个提交目标", stage.label, count, len(targets))
            for target in targets:
                url = JD_ORIGIN + stage.path
                if stage.label == PENDING_SERVICE:
                    logger.info("服务评价订单 %s %s", target.order_id, target.product_name)
                    if dry_run:
                        continue
                    url += f"?voteid=145&ruleid={quote(target.order_id, safe='')}"
                    data = _service_rating(target.order_id)
                    session, headers = account_session, account_headers
                else:
                    content = spider.generate_review(target.product_name, target.product_id)
                    logger.info(
                        "「%s」订单 %s %s\n%s", stage.label, target.order_id, target.product_name, content,
                    )
                    if dry_run:
                        continue
                    data = {
                        "orderId": target.order_id,
                        "productId": target.product_id,
                        "score": "5",
                        # 保留评价接口原有的文本编码方式。
                        "content": quote(content),
                        "anonymousFlag": "1",
                    }
                    if stage.label == PENDING_COMMENTS:
                        data["saveStatus"] = "1"
                        if images is not None:
                            uploaded = images.upload_from(spider.image_comments(target.product_id))
                            if uploaded:
                                data["imgs"] = uploaded
                            else:
                                logger.info(
                                    "订单 %s 商品 %s 将提交纯文字评价", target.order_id, target.product_id,
                                )
                        session = comment_session
                    else:
                        data["imgs"] = ""
                        session = account_session
                    headers = comment_headers

                result = submit_product_comment(
                    url, headers, data, logger, session=session, stage=stage.label,
                )
                if result is None:
                    return 1
                if result:
                    logger.info("「%s」提交成功，订单 %s", stage.label, target.order_id)
                time.sleep(stage.delay)

            if targets and not dry_run:
                counts = orders.counts()

        if dry_run:
            logger.info("预演结束")
            return 0

        pending = {
            stage.label: counts[stage.label] for stage in STAGES
            if counts[stage.label] and (review or stage.label != PENDING_FOLLOW_UPS)
        }
        if pending:
            summary = "，".join(f"{label} {count}" for label, count in pending.items())
            logger.warning("本轮结束，京东仍显示待处理项目（%s）", summary)
            return 1

        logger.info("本轮处理完成")
        return 0


def _service_rating(order_id):
    data = {"oid": order_id, "gid": "32", "sid": "186194", "stid": "0", "tags": ""}
    for code in (591, 592, 593, 899, 900):
        data[f"ro{code}"] = f"{code}A{random.randint(4, 5)}"
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="运行京东批量评价")
    parser.add_argument("--dry-run", action="store_true", help="预览评价流程，跳过京东提交和图片上传")
    parser.add_argument("--review", action="store_true", help="同时处理追评（默认关闭）")
    parser.add_argument("-lv", "--log-level", default="INFO", help="日志级别（默认 INFO）")
    parser.add_argument("-o", "--log-file", default="log.txt", help="日志路径（默认 log.txt，传入空字符串时关闭）")
    args = parser.parse_args()

    level = getattr(logging, args.log_level.upper(), logging.INFO)
    if not isinstance(level, int):
        level = logging.INFO

    logger = logging.getLogger("comment")
    logger.setLevel(level)
    logger.propagate = False
    formatter = logging.Formatter("%(asctime)s %(levelname)-8s %(message)s")
    with ExitStack() as stack:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        logger.addHandler(console)
        stack.callback(console.close)
        stack.callback(logger.removeHandler, console)

        try:
            if args.log_file:
                file_handler = logging.FileHandler(args.log_file, encoding="utf-8")
                file_handler.setFormatter(formatter)
                logger.addHandler(file_handler)
                stack.callback(file_handler.close)
                stack.callback(logger.removeHandler, file_handler)

            settings = load_settings()
            logger.info("开始京东评价%s", "预演" if args.dry_run else "")
            return run_workflow(settings, args.dry_run, args.review, logger)
        except (OrderPageError, ValueError, OSError) as exc:
            logger.error("%s", exc)
            return 1
        except KeyboardInterrupt:
            logger.warning("运行已中断")
            return 130


if __name__ == "__main__":
    raise SystemExit(main())
