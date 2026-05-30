#!/usr/bin/env python3
"""
Screen OCR — выделяешь область экрана, текст копируется в буфер обмена.
Горячая клавиша по умолчанию: Ctrl+Shift+Q
"""

import sys
import io
import time
import asyncio
import threading
import tkinter as tk
from PIL import ImageGrab, Image
import keyboard
import pyperclip

HOTKEY = 'ctrl+shift+q'


# ─── Оверлей выделения ────────────────────────────────────────────────────────

class SelectionOverlay:
    """Полупрозрачное окно во весь экран для выбора области."""

    def select(self) -> tuple | None:
        self._region = None
        done = threading.Event()

        def run():
            root = tk.Tk()
            root.attributes('-fullscreen', True)
            root.attributes('-alpha', 0.25)
            root.attributes('-topmost', True)
            root.overrideredirect(True)
            root.config(cursor='crosshair')
            root.configure(bg='black')

            canvas = tk.Canvas(root, bg='black', highlightthickness=0)
            canvas.pack(fill='both', expand=True)

            # Подсказка в центре
            canvas.create_text(
                root.winfo_screenwidth() // 2,
                root.winfo_screenheight() // 2,
                text='Выделите область мышью   •   Esc — отмена',
                fill='white', font=('Segoe UI', 14)
            )

            sx = sy = 0
            rect_id = [None]

            def press(e):
                nonlocal sx, sy
                sx, sy = e.x, e.y
                if rect_id[0]:
                    canvas.delete(rect_id[0])

            def drag(e):
                if rect_id[0]:
                    canvas.delete(rect_id[0])
                rect_id[0] = canvas.create_rectangle(
                    sx, sy, e.x, e.y,
                    outline='#ff3333', width=2,
                    fill='white', stipple='gray25'
                )

            def release(e):
                x1, y1 = min(sx, e.x), min(sy, e.y)
                x2, y2 = max(sx, e.x), max(sy, e.y)
                if x2 - x1 > 8 and y2 - y1 > 8:
                    self._region = (x1, y1, x2, y2)
                root.destroy()
                done.set()

            canvas.bind('<ButtonPress-1>', press)
            canvas.bind('<B1-Motion>', drag)
            canvas.bind('<ButtonRelease-1>', release)
            root.bind('<Escape>', lambda e: (root.destroy(), done.set()))
            root.mainloop()
            done.set()

        threading.Thread(target=run, daemon=True).start()
        done.wait()
        return self._region


# ─── Windows OCR ──────────────────────────────────────────────────────────────

async def _windows_ocr(image: Image.Image) -> str:
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.graphics.imaging import (
        BitmapDecoder, SoftwareBitmap, BitmapPixelFormat
    )
    from winsdk.windows.storage.streams import InMemoryRandomAccessStream, DataWriter
    from winsdk.windows.globalization import Language

    # Приоритет: язык системы → русский → английский
    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        for tag in ('ru', 'en-US'):
            engine = OcrEngine.try_create_from_language(Language(tag))
            if engine:
                break
    if engine is None:
        raise RuntimeError(
            'OCR-движок недоступен.\n'
            'Установите языковой пакет в Параметры → Время и язык → Язык.'
        )

    # PIL → PNG bytes → WinRT поток
    buf = io.BytesIO()
    image.convert('RGBA').save(buf, format='PNG')
    png_data = buf.getvalue()

    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(png_data)
    await writer.store_async()
    await writer.flush_async()
    writer.detach_stream()
    stream.seek(0)

    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()

    if bitmap.bitmap_pixel_format != BitmapPixelFormat.BGRA8:
        bitmap = SoftwareBitmap.convert(bitmap, BitmapPixelFormat.BGRA8)

    result = await engine.recognize_async(bitmap)
    return '\n'.join(line.text for line in result.lines)


def run_ocr(image: Image.Image) -> str:
    return asyncio.run(_windows_ocr(image))


# ─── Уведомление ─────────────────────────────────────────────────────────────

def notify(message: str, ok: bool = True, ms: int = 3000):
    def run():
        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes('-topmost', True)
        root.attributes('-alpha', 0.93)

        bg = '#1e2a1e' if ok else '#2a1e1e'
        fg = '#c8e6c9' if ok else '#ffcdd2'

        label = tk.Label(
            root, text=message,
            bg=bg, fg=fg,
            font=('Segoe UI', 10),
            padx=16, pady=12,
            wraplength=360, justify='left'
        )
        label.pack()
        root.update_idletasks()

        w = root.winfo_reqwidth()
        h = root.winfo_reqheight()
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        root.geometry(f'{w}x{h}+{sw - w - 16}+{sh - h - 60}')

        root.after(ms, root.destroy)
        root.mainloop()

    threading.Thread(target=run, daemon=True).start()


# ─── Основной поток ───────────────────────────────────────────────────────────

def capture_and_recognize():
    region = SelectionOverlay().select()
    if not region:
        return

    time.sleep(0.08)  # дать оверлею исчезнуть до скриншота
    image = ImageGrab.grab(bbox=region)

    try:
        text = run_ocr(image).strip()
    except Exception as ex:
        notify(f'Ошибка OCR:\n{ex}', ok=False, ms=5000)
        return

    if text:
        pyperclip.copy(text)
        preview = text[:140] + ('…' if len(text) > 140 else '')
        notify(f'Скопировано в буфер:\n{preview}')
    else:
        notify('Текст не найден', ok=False)


def main():
    print(f'Screen OCR запущен. Горячая клавиша: {HOTKEY}')
    print('Нажмите Ctrl+C для выхода.')
    keyboard.add_hotkey(HOTKEY, capture_and_recognize)
    try:
        keyboard.wait()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
