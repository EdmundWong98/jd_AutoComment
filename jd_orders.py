"""读取京东评价中心的计数和待处理订单。"""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import requests
from lxml import etree

from jd_response import decode_response

JD_ORIGIN = "https://club.jd.com"
ORDER_LIST_URL = f"{JD_ORIGIN}/myJdcomments/myJdcomment.action"
PENDING_COMMENTS = "待评价订单"
PENDING_FOLLOW_UPS = "待追评"
PENDING_SERVICE = "服务评价"
PAGE_SIZE = 20

_TABS = '//*[@id="main"]/div[2]/div[1]/div/ul/li'
_TABLES = '//*[@id="main"]/div[2]/div[2]/table'
_PRODUCT_LINKS = "td[1]/div[1]/div[2]/div/a"
_PRODUCT_ID = re.compile(r"/(\d+)(?:\.html)?/?$")


class OrderPageError(Exception):
    """评价中心无法读取或页面结构与预期不符。"""


@dataclass(frozen=True)
class OrderTarget:
    order_id: str
    product_name: str
    product_id: str = ""


class JDOrders:
    def __init__(self, session, headers, logger):
        self.session = session
        self.headers = headers
        self.logger = logger

    def _fetch(self, params=None):
        try:
            response = self.session.get(
                ORDER_LIST_URL, params=params, headers=self.headers, timeout=30,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise OrderPageError(f"读取评价中心失败（{type(exc).__name__}）") from exc

        if response.status_code != 200:
            raise OrderPageError(f"评价中心返回 HTTP {response.status_code}，请检查登录状态")

        try:
            # 文本解码失败时，让 lxml 根据页面的 HTML meta 判断编码。
            try:
                markup = decode_response(response)
            except UnicodeError:
                markup = response.content
            page = etree.HTML(markup)
        except (ValueError, LookupError, etree.LxmlError) as exc:
            raise OrderPageError("评价中心返回无法解析的 HTML") from exc

        if page is None or not page.xpath('//*[@id="main"]'):
            raise OrderPageError("评价中心页面缺少订单区域，请检查登录状态")
        return page

    def counts(self):
        counts = {}
        for tab in self._fetch().xpath(_TABS):
            label = "".join(tab.xpath("a/text()")).strip()
            if label not in (PENDING_COMMENTS, PENDING_FOLLOW_UPS, PENDING_SERVICE, "已评价"):
                continue

            raw_count = "".join(tab.xpath("b/text()")).strip().replace(",", "")
            if raw_count and not raw_count.isdecimal():
                raise OrderPageError(f"评价中心的「{label}」数量无法识别")
            counts[label] = int(raw_count) if raw_count else 0

        for label in (PENDING_COMMENTS, PENDING_FOLLOW_UPS, PENDING_SERVICE):
            if label not in counts:
                raise OrderPageError(f"评价中心缺少「{label}」入口，请检查登录状态或页面结构")
        self.logger.info("  ".join(f"{label} {count}" for label, count in counts.items()))
        return counts

    def targets(self, stage, sort, count):
        targets = {}
        page_count = (count + PAGE_SIZE - 1) // PAGE_SIZE
        for page_number in range(1, page_count + 1):
            page = self._fetch({"sort": sort, "page": page_number})
            tables = page.xpath(_TABLES)
            if not tables:
                self.logger.warning("「%s」第 %s 页缺少订单表格", stage, page_number)

            for table in tables:
                order_id = ""
                for row in table.xpath("tr | tbody/tr"):
                    classes = row.get("class", "").split()
                    if stage == PENDING_COMMENTS and "tr-th" in classes:
                        order_id = row.xpath('normalize-space(td/span[3]/a)')
                    if "tr-bd" not in classes:
                        continue

                    items = _row_targets(row, stage, order_id)
                    if not items:
                        self.logger.warning("「%s」第 %s 页有一条无法识别的商品记录", stage, page_number)
                    for item in items:
                        targets.setdefault((item.order_id, item.product_id), item)
        return list(targets.values())


def _row_targets(row, stage, order_id):
    links = row.xpath(_PRODUCT_LINKS)
    if stage == PENDING_SERVICE:
        oid = row.xpath("normalize-space(td[4]/div/a[1]/@oid)")
        if oid:
            name = links[0].xpath("normalize-space(.)") if links else ""
            return [OrderTarget(oid, name)]
        return []

    if stage == PENDING_FOLLOW_UPS:
        action = row.xpath("normalize-space(td[3]/div/a/@href)")
        try:
            url = urlsplit(action)
        except ValueError:
            return []
        if not url.path.endswith("/productPublish.action") or url.scheme not in ("", "http", "https"):
            return []
        params = parse_qs(url.query)
        product_id = params.get("sku", [""])[0]
        oid = params.get("orderId", [""])[0]
        if product_id.isdecimal() and oid and links:
            return [OrderTarget(oid, links[0].xpath("normalize-space(.)"), product_id)]
        return []

    items = []
    for link in links:
        try:
            url = urlsplit(link.get("href", ""))
        except ValueError:
            continue
        match = _PRODUCT_ID.search(url.path)
        name = link.xpath("normalize-space(.)")
        if order_id and name and match and url.scheme in ("", "http", "https"):
            items.append(OrderTarget(order_id, name, match.group(1)))
    return items
