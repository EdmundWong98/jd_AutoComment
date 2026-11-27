"""处理普通评价的可选图片附件。"""

import hashlib
import io
import random
import re
import uuid
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageOps

from jd_orders import JD_ORIGIN, ORDER_LIST_URL

_MAX_DOWNLOAD_SIZE = 16 * 1024 * 1024
_MAX_UPLOAD_SIZE = 2 * 1024 * 1024
_MAX_DIMENSION = 1200
_UPLOAD_URL = f"{JD_ORIGIN}/myJdcomments/ajaxUploadImage.action"
_IMAGE_PREFIX = "//img20.360buyimg.com/shaidan/s645x515_"
_IMAGE_PATH = re.compile(r"(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_-]+\.jpg", re.I)


class JDImages:
    def __init__(self, session, headers, logger):
        self.session = session
        self.headers = {
            **headers,
            "Referer": ORDER_LIST_URL,
            "Origin": JD_ORIGIN,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "*/*",
        }
        self.logger = logger
        self._used_fingerprints = set()

    def upload_from(self, entries):
        urls = {}
        for entry in entries:
            value = entry.get("imageUrl")
            if not isinstance(value, str):
                continue
            value = value.strip()
            if value.startswith("//"):
                value = "https:" + value
            try:
                url = urlsplit(value)
            except ValueError:
                continue
            if url.scheme == "https" and url.hostname and not url.username and not url.password:
                urls.setdefault(value, None)

        if not urls:
            self.logger.info("没有可用的评价图片链接")
            return ""

        selected = random.sample(list(urls), min(2, len(urls)))
        self.logger.info("准备处理评价图片，本次选取 %s 张（共 %s 张可用）", len(selected), len(urls))

        images = []
        for url in selected:
            try:
                original = self._download(url)
                fingerprint = hashlib.sha256(original).digest()
                if fingerprint in self._used_fingerprints:
                    self.logger.info("本轮已上传过相同图片，跳过")
                    continue
                image = _prepare_jpeg(original)
            except (requests.RequestException, OSError, ValueError,
                    Image.DecompressionBombError) as exc:
                self.logger.warning("图片下载或处理失败（%s），跳过该图片", type(exc).__name__)
                continue

            path = self._upload(image)
            if path:
                self._used_fingerprints.add(fingerprint)
                images.append(_IMAGE_PREFIX + path)

        self.logger.info("评价图片上传结果，成功 %s/%s 张", len(images), len(selected))
        return ",".join(images)

    def _download(self, url):
        with self.session.get(
            url, headers={"Cookie": ""}, timeout=30, stream=True, allow_redirects=False,
        ) as response:
            if response.status_code != 200:
                raise ValueError(f"下载图片返回 HTTP {response.status_code}")

            data = bytearray()
            for chunk in response.iter_content(chunk_size=64 * 1024):
                data.extend(chunk)
                if len(data) > _MAX_DOWNLOAD_SIZE:
                    raise ValueError("图片超过下载大小限制")
            return data

    def _upload(self, data):
        filename = f"IMG_{uuid.uuid4().hex}.jpg"
        files = {
            "name": (None, filename),
            "Filedata": (filename, data, "image/jpeg"),
            "upload": (None, "Submit Query"),
        }
        self.logger.info("正在上传评价图片（%.1f KiB）", len(data) / 1024)
        try:
            response = self.session.post(
                _UPLOAD_URL, headers=self.headers, files=files, timeout=30,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            self.logger.warning("图片上传失败（%s），跳过该图片", type(exc).__name__)
            return None

        path = response.text.strip().strip('"')
        if response.status_code == 200 and _IMAGE_PATH.fullmatch(path):
            if not any(part in (".", "..") for part in path.split("/")):
                return path
        self.logger.warning("图片上传响应无有效路径（HTTP %s），跳过该图片", response.status_code)
        return None


def _prepare_jpeg(data):
    with Image.open(io.BytesIO(data)) as source:
        if source.width * source.height > 24_000_000:
            raise ValueError("图片超过像素限制")
        image = ImageOps.exif_transpose(source).convert("RGB")
    with image:
        image.thumbnail((_MAX_DIMENSION, _MAX_DIMENSION), Image.Resampling.LANCZOS)
        for quality in (90, 80, 70, 60, 50, 40):
            with io.BytesIO() as output:
                image.save(output, format="JPEG", quality=quality)
                if output.tell() <= _MAX_UPLOAD_SIZE:
                    return output.getvalue()
    raise ValueError("图片压缩后仍超过上传大小限制")
