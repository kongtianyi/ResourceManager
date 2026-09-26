# -*- coding: utf-8 -*-
"""open_clip 封装：懒加载、零样本场景判定。"""
from .models import CAT_CHAT, CAT_SCREENSHOT, CAT_SCENERY, CAT_MEME, CAT_OTHER

PROMPTS = [
    "a screenshot of a chat conversation, instant messaging with speech bubbles, like WeChat, QQ or WhatsApp",
    "a screenshot of a phone or computer screen: an app interface, home screen, settings, web page, map, or video game",
    "a scanned document, receipt, ticket, certificate, or an image that is almost entirely text",
    "an outdoor or indoor photo of scenery: landscape, mountains, sea, sky, plants, flowers, street, building or room",
    "a funny internet meme or a cartoon emoji sticker, often with large caption text",
    "a photo of food or drinks on a table",
    "a photo focused on an object, product, animal or random item",
]
LABELS = [CAT_CHAT, CAT_SCREENSHOT, CAT_OTHER, CAT_SCENERY, CAT_MEME, CAT_OTHER, CAT_OTHER]


class SceneEngine:
    def __init__(self, device: str = "auto", logger=None):
        self.device = device
        self.log = logger
        self._m = None
        self._pre = None
        self._tf = None
        self._dev = "cpu"
        self._torch = None

    def load(self):
        if self._m is not None:
            return
        import torch, open_clip
        self._torch = torch
        self._dev = 'cuda' if (self.device in ('auto', 'cuda') and torch.cuda.is_available()) else 'cpu'
        m, _, pre = open_clip.create_model_and_transforms('ViT-B-32', pretrained='laion2b_s34b_b79k')
        self._m = m.to(self._dev).eval()
        self._pre = pre
        tok = open_clip.get_tokenizer('ViT-B-32')
        self._tok = tok
        with torch.no_grad():
            tf = self._m.encode_text(tok(PROMPTS).to(self._dev))
            self._tf = tf / tf.norm(dim=-1, keepdim=True)
        if self.log:
            self.log.info("CLIP 就绪 device=%s" % self._dev)

    def available(self) -> bool:
        return self._m is not None

    # ---------- 语义找图用的向量接口 ----------
    def embed_image(self, pil_img):
        """图像 -> L2 归一化 CLIP 向量 (np.float32[512])。未加载/失败返回 None。"""
        if self._m is None:
            return None
        torch = self._torch
        try:
            with torch.no_grad():
                x = self._pre(pil_img.convert('RGB')).unsqueeze(0).to(self._dev)
                f = self._m.encode_image(x)
                f = f / f.norm(dim=-1, keepdim=True)
            return f.squeeze(0).float().cpu().numpy()
        except Exception:
            return None

    def embed_text(self, text):
        """查询文本 -> L2 归一化 CLIP 向量。中文查询建议同时给英文描述效果更好。"""
        if self._m is None or not (text or "").strip():
            return None
        torch = self._torch
        try:
            with torch.no_grad():
                t = self._tok([text]).to(self._dev)
                f = self._m.encode_text(t)
                f = f / f.norm(dim=-1, keepdim=True)
            return f.squeeze(0).float().cpu().numpy()
        except Exception:
            return None

    def label(self, pil_img) -> str:
        if self._m is None:
            # 无 CLIP 时的兜底：极小图视为表情包，否则风景
            w, h = pil_img.size
            return CAT_MEME if (0 < max(w, h) < 400) else CAT_SCENERY
        torch = self._torch
        try:
            with torch.no_grad():
                x = self._pre(pil_img.convert('RGB')).unsqueeze(0).to(self._dev)
                f = self._m.encode_image(x); f = f / f.norm(dim=-1, keepdim=True)
                idx = int((f @ self._tf.T).squeeze(0).argmax().item())
            return LABELS[idx]
        except Exception:
            return CAT_SCENERY
