"""读取商品参考评价，并在配置 API Key 时生成评价内容。"""

import random
import re

import openai
import zhon.hanzi
from curl_cffi import requests

from jd_orders import JD_ORIGIN
from jd_response import parse_image_comments

_COMMENT_URL = f"{JD_ORIGIN}/discussion/getProductPageImageCommentList.action"
_COMMENT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/75.0.3770.142 Safari/537.36"
)
_SENTENCE = re.compile(zhon.hanzi.sentence)

_DEFAULT_COMMENTS = (
    "商品包装得很好，没有破损，物流速度也很快，第二天就到了。实物质量很好，跟描述一致，用起来很顺手。"
    "客服服务也很周到，耐心解答了我的问题，购物体验很满意。",
    "物流特别快，两天就收到货了，包装也很结实。商品本身质量没得说，很有质感。客服态度很友好，"
    "细心帮我确认了信息，整个过程都很顺利，非常省心的一次购物。",
    "收货比预期快，物流小哥服务也不错。打开包装后发现产品质量很好，没有任何瑕疵。客服反应很快，"
    "态度特别好，主动提醒我注意事项，感觉非常贴心和专业。",
    "物流送达很及时，收到的时候包装完好无损。商品用起来感觉不错，做工也挺精细的。"
    "客服沟通很顺畅，态度友善又专业，整个购买过程让我非常安心和愉快。",
    "下单后很快就收到货了，物流速度真的很给力。商品质量出乎意料地好，手感和做工都很满意。"
    "客服态度也很好，有问必答，回复很及时，非常贴心，整体购物体验非常棒！",
)
_GIFT_COMMENTS = (
    "赠品挺好的。",
    "很贴心，能有这样免费赠送的赠品!",
    "正好想着要不要多买一份增值服务，没想到还有这样的赠品。",
    "赠品正合我意。",
    "赠品很好，挺不错的。",
    "本来买了产品以后还有些担心。但是看到赠品以后就放心了。",
    "不论品质如何，至少说明店家对客的态度很好！",
    "我很喜欢这些商品！",
    "我对于商品的附加值很在乎，恰好这些赠品为这件商品提供了这样的附加值，这令我很满意。",
    "感觉现在的网购环境越来越好了，以前网购的时候还没有这么多贴心的赠品和增值服务。",
    "第一次用京东，被这种赠品和增值服务的良好态度感动到了。",
    "赠品还行。",
)


class JDSpider:
    def __init__(self, session, cookie, api_key, logger):
        self.session = session
        self.cookie = cookie
        self.api_key = api_key
        self.logger = logger
        self.client = None
        self._cache = {}

    def close(self):
        if self.client is not None:
            self.client.close()

    def image_comments(self, product_id):
        if product_id in self._cache:
            return self._cache[product_id]

        headers = {
            "Referer": f"https://item.jd.com/{product_id}.html",
            "User-Agent": _COMMENT_USER_AGENT,
            "Cookie": self.cookie,
            "Accept": "application/json, text/plain, */*",
        }
        try:
            response = self.session.get(
                _COMMENT_URL, params={"productId": product_id}, headers=headers,
                timeout=30, allow_redirects=False,
            )
            data = parse_image_comments(response)
        except (requests.RequestsError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            self.logger.warning("读取商品 %s 的参考评价失败（%s）", product_id, reason)
            return []

        entries = [item for item in data["imgComments"]["imgList"] if isinstance(item, dict)]
        self._cache[product_id] = entries
        return entries

    def generate_review(self, product_name, product_id):
        if any(word in product_name for word in ("赠品", "非实物", "增值服务")):
            return random.choice(_GIFT_COMMENTS)

        if self.api_key:
            sentences = []
            for item in self.image_comments(product_id):
                review = item.get("commentVo")
                content = review.get("content") if isinstance(review, dict) else None
                if isinstance(content, str):
                    sentences.extend(
                        sentence for sentence in _SENTENCE.findall(" ".join(content.splitlines()))
                        if len(sentence) > 1
                    )
                if len(sentences) >= 15:
                    break
            if sentences:
                generated = self._generate(product_name, sentences[:15])
                if generated:
                    return generated

        self.logger.debug("商品 %s 使用默认评价文案", product_id)
        return random.choice(_DEFAULT_COMMENTS)

    def _generate(self, product_name, sentences):
        reference = "\n".join(sentences)
        prompt = (
            f"根据以下公开评价，为「{product_name}」起草一条自然、口语化的中文评价。"
            "评价控制在 80 到 100 字，只输出评价正文，避免提及其他商品或品牌。\n"
            f"公开评价参考：\n{reference}"
        )
        try:
            if self.client is None:
                self.client = openai.OpenAI(
                    api_key=self.api_key, base_url="https://api.deepseek.com", timeout=30,
                )
            response = self.client.chat.completions.create(
                model="deepseek-chat",
                messages=[{"role": "user", "content": prompt}],
                temperature=1.0,
                max_tokens=150,
            )
        except openai.OpenAIError as exc:
            self.logger.warning("生成评价失败（%s），使用默认文案", type(exc).__name__)
            return None
        if response.choices:
            content = response.choices[0].message.content
            return content.strip() if content else None
        return None
