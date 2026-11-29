"""Wire actions/camera_vision.py into IRA. Idempotent: safe to run twice.

Run from the Application folder:  python apply_patch.py
"""
from pathlib import Path

root = Path(__file__).resolve().parent
main = root / "core" / "main.py"
sp = root / "actions" / "screen_processor.py"

# 1. Fast voice route in _dispatch_open_command, right after the 3D Studio block.
src = main.read_text(encoding="utf-8")
anchor = '            print(f"[Studio] fast command skipped: {studio_error}")\n'
route = '''
        # Live webcam vision: "what are you seeing through my camera", "look at me",
        # "what am I wearing", "and now?" (fresh frame), "keep watching" / "stop watching".
        try:
            from actions import camera_vision
            if camera_vision.match(command):
                self.ui.write_log("SYS: Looking through the webcam...")
                loop = asyncio.get_running_loop()
                answer = await loop.run_in_executor(
                    None, lambda: camera_vision.handle(command, speak=self.speak)
                )
                if answer:
                    try:
                        from core import vision
                        if vision.last_provider:
                            self.ui.set_ai_provider(vision.last_provider)
                    except Exception:
                        pass
                    try:
                        self._log_seen("camera", command, answer)
                    except Exception:
                        pass
                    return answer
        except Exception as camera_error:
            print(f"[CameraVision] fast command skipped: {camera_error}")
'''
if "camera_vision" not in src:
    assert src.count(anchor) == 1, "Studio anchor not found exactly once in main.py"
    src = src.replace(anchor, anchor + route)
    main.write_text(src, encoding="utf-8")
    print("main.py: camera route added")
else:
    print("main.py: already patched")

# 2. The screen_process tool's camera angle uses the same short-answer path.
src = sp.read_text(encoding="utf-8")
old = '''    angle = (angle or "screen").strip().lower()
    if angle == "camera":
        image_bytes, mime = _capture_camera()
'''
new = '''    angle = (angle or "screen").strip().lower()
    if angle == "camera":
        from actions.camera_vision import look
        answer = look(question)
        if speak:
            speak(answer)
        return answer
    if angle == "camera":
        image_bytes, mime = _capture_camera()
'''
if "camera_vision" not in src:
    assert src.count(old) == 1, "vision_text anchor not found in screen_processor.py"
    sp.write_text(src.replace(old, new), encoding="utf-8")
    print("screen_processor.py: camera angle now uses camera_vision.look")
else:
    print("screen_processor.py: already patched")
