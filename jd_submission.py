"""评价单次提交并区分成功、拒绝与未知结果。"""

import json

import requests as http_requests
from curl_cffi import requests

from jd_response import decode_response


def submit_product_comment(url, headers, data, logger, *, session=None, stage="普通评价"):
    """返回 True（成功）、False（明确拒绝）或 None（结果未知）。"""
    order_id = data.get("orderId") or data.get("oid")
    product_id = data.get("productId", "-")
    client = requests if session is None else session
    try:
        response = client.post(
            url, headers=headers, data=data, timeout=30,
            allow_redirects=False, verify=True,
        )
    except (requests.RequestsError, http_requests.RequestException) as exc:
        logger.error(
            "「%s」提交结果未知，订单 %s 商品 %s（%s）。请到京东核对后再运行",
            stage, order_id, product_id, type(exc).__name__,
        )
        return None

    try:
        payload = json.loads(decode_response(response))
    except (ValueError, LookupError):
        payload = None

    if response.status_code == 200 and isinstance(payload, dict):
        if payload.get("success") is True:
            return True
        if payload.get("success") is False:
            logger.warning("京东拒绝「%s」，订单 %s 商品 %s", stage, order_id, product_id)
            return False

    logger.error(
        "「%s」提交结果未知，订单 %s 商品 %s（HTTP %s，Content-Type=%r，bytes=%s）。"
        "请到京东核对后再运行",
        stage, order_id, product_id, response.status_code,
        response.headers.get("Content-Type", ""), len(response.content),
    )
    return None
