"""图片 OCR 服务：后台线程串行识别图片文字，结果经 Qt 信号回传主线程。

设计要点（见 docs/technical.md 4.5）：
- 单后台线程 + queue.Queue 串行处理，避免并发加载多份模型、占满内存。
- RapidOCR 引擎懒加载：首次识别才初始化（模型加载较慢，几秒）。
- 识别结果经 result_ready(item_id, text) 跨线程回传，主线程更新 store 与界面。
"""
import queue
import threading

from PySide6.QtCore import QObject, Signal


class OcrService(QObject):
    """后台串行 OCR。submit() 提交 (item_id, image_path)，完成后发 result_ready(item_id, text)。"""

    result_ready = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._queue = queue.Queue()
        self._engine = None
        self._engine_lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="ocr-worker", daemon=True)
        self._thread.start()

    def submit(self, item_id, image_path):
        """提交一张待识别的图片（非阻塞，立即返回）。"""
        self._queue.put((item_id, image_path))

    def _get_engine(self):
        with self._engine_lock:
            if self._engine is None:
                # 延迟导入：依赖未安装时不影响应用其他功能启动
                from rapidocr_onnxruntime import RapidOCR

                self._engine = RapidOCR()
            return self._engine

    def _run(self):
        while True:
            item_id, image_path = self._queue.get()
            text = self._recognize(image_path)
            if text is not None:
                self.result_ready.emit(item_id, text)

    def _recognize(self, image_path):
        try:
            engine = self._get_engine()
            result, _elapse = engine(image_path)
            if not result:
                return ""
            lines = []
            for line in result:
                if line and len(line) > 1:
                    txt = str(line[1]).strip()
                    if txt:
                        lines.append(txt)
            return "\n".join(lines)
        except Exception:
            # 引擎失败（模型缺失/依赖损坏等）返回 None：不标记 ocrDone，下次启动重试
            return None
