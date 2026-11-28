"""
FlowPilot Floating Robot Mascot Companion ("Pilot")
Standalone, draggable animated robot companion that sits anywhere on your desktop.

Features:
- Pure robot companion widget (no text clutter or "Ctrl+Shift+Space" labels).
- Fully moveable: Drag and drop to any corner or location on your screen.
- Auto-saves position across app restarts (hud_x, hud_y).
- Context menu with one-click "Snap to Corner" shortcuts.
- Real-time voice reactions:
  - Antennas radiate sound arcs with audio volume.
  - Expressive eyes with natural blinking and voice-reactive pupil dilation.
  - Thinking spirals during polishing/transcription.
  - Celebratory happy smile (^_^) upon pasting into the target window.
- Single-click to start/stop dictation.
- Win32 WS_EX_NOACTIVATE to prevent stealing editor focus.
"""

import sys
import math
import random
import ctypes
from pathlib import Path
from typing import Optional, Dict, Any

from PySide6.QtWidgets import (
    QWidget, QProgressBar, QMenu, QApplication
)
from PySide6.QtCore import Qt, QPoint, Signal, QTimer, QRectF, QElapsedTimer
from PySide6.QtGui import (
    QPainter, QColor, QBrush, QPen, QLinearGradient, QRadialGradient, QFont, QPixmap
)

from ui.companion_renderer import CompanionRenderer

# Win32 Constants for Non-Activating Window
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

try:
    import ui.pet_sprites as ps
except Exception:
    try:
        import pet_sprites as ps
    except Exception:
        ps = None

# Accessible state names; "Recording" is reported only after audio is flowing.
_HUD_STATE_NAMES = {
    "idle": "Idle",
    "starting": "Opening microphone, wait",
    "starting_recording": "Opening microphone, wait",
    "listening": "Recording",
    "recording": "Recording",
    "stopping": "Processing",
    "processing": "Processing",
    "transcribing": "Processing",
    "validating": "Processing",
    "formatting": "Processing",
    "pasted": "Inserted",
    "success": "Inserted",
    "unverified": "Sent, unverified",
    "error": "Error",
    "cancelled": "Cancelled",
}

# Visible text badges drawn inside the HUD (it never takes focus), so the cue works with
# chimes off. They must fit the narrowest normal style, the 68 px Signal pill.
_OPENING_STATES = ("starting", "starting_recording")
_RECORDING_STATES = ("listening", "recording")
OPENING_BADGE = "Opening…"
RECORDING_BADGE = "Recording"
OPENING_BADGE_MAX_MS = 10000   # cleared earlier by the next state
RECORDING_BADGE_MS = 1500      # then the recording animation carries the cue


class FloatingHUD(QWidget):
    """
    Desktop Companion Widget:
    - "mascot": Pilot the Robot Mascot
    - "kitty": SondeR-Cat Pixel Kitty Companion
    - "edge_line": Wispr Flow Docked Edge Line
    - "wave_bar": Wispr Soundwave Equalizer
    """
    toggle_requested = Signal()
    cancel_requested = Signal()
    recopy_requested = Signal()
    dashboard_requested = Signal()
    settings_requested = Signal()
    studio_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._current_state = "idle"
        self._presentation_style = "normal"
        self._toast_message: Optional[str] = None
        self._toast_timer: Optional[QTimer] = None
        self._edge_original_pos = None
        self._audio_level = 0.0
        self._is_muted = False
        self._tick = 0
        self._is_blinking = False
        self._blink_counter = 0

        # Load persisted companion configuration from CompanionStore
        try:
            from engine.companion_store import get_companion_store
            store = get_companion_store()
            c_data = store.get_all()
            self._visual_style = c_data.get("selected_asset_id", "kitty")
            self._cat_palette = c_data.get("cat_palette", "orange tabby")
            self._cat_sound = c_data.get("cat_sound", True)
            self._appearance_locked = c_data.get("appearance_locked", True)
            self._motion_preset = c_data.get("motion_preset", "gentle_bob")
            self._reduced_motion = c_data.get("reduced_motion", False)
        except Exception:
            self._visual_style = "kitty"
            self._cat_palette = "orange tabby"
            self._cat_sound = True
            self._appearance_locked = True
            self._motion_preset = "gentle_bob"
            self._reduced_motion = False

        # Cat animation state tracking
        self._cat_frame = "sit_a"
        self._cat_knead_step = 0
        self._cat_flip = False
        self._cat_pixmap_cache = {}
        self._custom_pixmap_cache = {}
        self._suppress_next_release = False

        # Mouse dragging tracking
        self._drag_start_pos = QPoint()
        self._drag_offset = QPoint()
        # High-precision elapsed timer for frame-rate-independent animation
        self._elapsed_timer = QElapsedTimer()
        self._elapsed_timer.start()
        self._state_timer = QElapsedTimer()
        self._state_timer.start()

        self._init_ui()

        # Animation timer (30 FPS for fluid procedural animation)
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._sync_animation_timer()

    def _apply_style_dimensions(self):
        w, h = CompanionRenderer.get_preferred_size(self._visual_style)
        self.setFixedSize(w, h)

    def _init_ui(self):
        # Frameless, Always on Top, Tool Window
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint |
            Qt.FramelessWindowHint |
            Qt.Tool |
            Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self._apply_style_dimensions()
        self.setCursor(Qt.PointingHandCursor)

        # Audio level bar (maintained for backward test compatibility)
        self.level_bar = QProgressBar(self)
        self.level_bar.setRange(0, 100)
        self.level_bar.setValue(0)
        self.level_bar.hide()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_animation_timer()
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | WS_EX_NOACTIVATE | WS_EX_TOPMOST)
            except Exception as e:
                print(f"[FloatingHUD Warning] Could not apply WS_EX_NOACTIVATE: {e}")

    def hideEvent(self, event):
        self._anim_timer.stop()
        super().hideEvent(event)

    def _sync_animation_timer(self):
        if not hasattr(self, "_anim_timer"):
            return
        animate = self.isVisible() and not self._reduced_motion and self._presentation_style != "edge"
        if not animate:
            if self._anim_timer.isActive():
                self._anim_timer.stop()
            return

        st = getattr(self, "_current_state", "idle")
        active = st in ("listening", "recording", "processing", "transcribing", "validating", "pasted", "success")
        target_interval = 33 if active else 300

        if not self._anim_timer.isActive():
            self._anim_timer.start(target_interval)
        elif self._anim_timer.interval() != target_interval:
            self._anim_timer.setInterval(target_interval)

    def set_presentation(self, presentation: str):
        """Change only live rendering; never mutate the selected companion or placement."""
        if presentation not in ("normal", "edge"):
            raise ValueError("Invalid companion presentation")
        if presentation == self._presentation_style:
            self._sync_animation_timer()
            return
        if presentation == "edge":
            self._edge_original_pos = self.pos()
            self._presentation_style = "edge"
            self.setFixedSize(*CompanionRenderer.get_preferred_size("signal_edge"))
            screen = self.screen() or QApplication.primaryScreen()
            if screen:
                geom = screen.availableGeometry()
                self.move(geom.right() - self.width() - 6, geom.center().y() - self.height() // 2)
        else:
            self._presentation_style = "normal"
            self._apply_style_dimensions()
            if self._edge_original_pos is not None:
                self.move(self._edge_original_pos)
                self._edge_original_pos = None
        self._sync_animation_timer()
        self.update()

    def set_hotkey_info(self, hotkey_str: str, mode: str = "toggle"):
        # Tooltip with clean hotkey guidance
        self._hotkey_str = hotkey_str
        self._hotkey_mode = mode
        clean_hk = hotkey_str.replace("<", "").replace(">", "").strip()
        companion_name = "Pixel Kitty" if self._visual_style == "kitty" else "Pilot"
        tip = f"{companion_name} — Click or hold {clean_hk} to dictate"
        self.setToolTip(tip)

    def _play_meow(self):
        if not self._cat_sound:
            return
        try:
            sound_path = Path(__file__).resolve().parent.parent / "assets" / "sounds" / "meow.wav"
            if sound_path.exists() and sys.platform == "win32":
                import winsound
                winsound.PlaySound(str(sound_path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception:
            pass

    def show_toast(self, message: str, duration_ms: int = 3500):
        """Displays non-intrusive HUD toast without stealing window focus."""
        self.setToolTip(f"📋 {message}")
        self._set_toast(message, duration_ms)

    def _set_toast(self, message: str, duration_ms: int) -> None:
        self._toast_message = message
        if self._toast_timer is None:
            self._toast_timer = QTimer(self)
            self._toast_timer.setSingleShot(True)
            self._toast_timer.timeout.connect(self._clear_toast)
        self._toast_timer.start(duration_ms)
        self.update()

    def _clear_toast(self):
        self._toast_message = None
        self.update()

    def _update_state_badge(self, old_state: str, st: str) -> None:
        """Show "Opening…" while the microphone opens and "Recording" once audio flows."""
        if self._presentation_style == "edge":
            return  # the 14 px edge line has no room for text; its animation is the cue
        if st in _OPENING_STATES:
            self._set_toast(OPENING_BADGE, OPENING_BADGE_MAX_MS)
        elif st in _RECORDING_STATES:
            if old_state not in _RECORDING_STATES:
                self._set_toast(RECORDING_BADGE, RECORDING_BADGE_MS)
        elif self._toast_message in (OPENING_BADGE, RECORDING_BADGE):
            if self._toast_timer is not None:
                self._toast_timer.stop()
            self._clear_toast()

    def update_state(self, state: str, extra: Optional[Dict[str, Any]] = None):
        extra = extra or {}
        st = state.lower()

        if st == "audio_level":
            lvl = float(extra.get("level", 0.0))
            self._audio_level = max(0.0, min(1.0, lvl))
            self.level_bar.setValue(min(int(lvl * 100), 100))
            return

        if extra.get("copied_to_clipboard"):
            self.show_toast("Copied to clipboard (Press Ctrl+V)", duration_ms=3500)
        elif extra.get("injection_status") == "FAILED_RECOVERY_AVAILABLE":
            self.show_toast("Saved to recovery (Shift+Alt+X to copy)", duration_ms=3500)

        if (st in ("pasted", "success") and not extra.get("injection_confirmed", True)) or st in ("unverified", "sent_unverified"):
            st = "unverified"

        # Name the state for screen readers and observers. "Recording" is only shown once
        # the orchestrator reports audio flowing; while the microphone opens, say so.
        hud_name = _HUD_STATE_NAMES.get(st)
        if hud_name:
            self.setWindowTitle(f"FlowPilot: {hud_name}")
            self.setAccessibleName(f"FlowPilot: {hud_name}")
        if st in ("starting", "starting_recording"):
            self.setToolTip("Opening the microphone — start speaking when Recording appears")

        if st in ("listening", "recording"):
            self._is_muted = bool(extra.get("is_muted", False))
            if self._is_muted:
                self._audio_level = 0.0
                self.setToolTip("Microphone muted — hold the mute shortcut to resume")
        else:
            self._is_muted = False

        self._is_unverified = (st == "unverified")

        if st == "unverified":
            notice = extra.get("notice", "Sent — unverified target (please check)")
            self.setToolTip(f"⚠️ {notice} — Click to copy")
        elif st in ("pasted", "success"):
            lang = extra.get("language") or extra.get("history_entry", {}).get("language")
            task = extra.get("task")
            if task == "translate":
                self.setToolTip(f"✓ FlowPilot: Translated ({lang.upper() if lang else 'Multilingual'} ➔ EN) & Confirmed")
            elif lang and lang not in ("en", "unknown"):
                self.setToolTip(f"✓ FlowPilot: Inserted & confirmed [{lang.upper()}]")
            else:
                self.setToolTip("✓ FlowPilot: Inserted & confirmed")
        elif st in ("idle", "error", "cancelled"):
            self.set_hotkey_info(getattr(self, "_hotkey_str", "<ctrl>+<shift>+<space>"), getattr(self, "_hotkey_mode", "toggle"))

        old_state = self._current_state
        if CompanionRenderer.normalize_state(old_state) != CompanionRenderer.normalize_state(st):
            self._state_timer.restart()
        self._current_state = st
        self._update_state_badge(old_state, st)

        if self._current_state in ("listening", "recording"):
            self.level_bar.setValue(0)
            self.level_bar.show()
            if old_state not in ("listening", "recording") and self._visual_style == "kitty":
                self._play_meow()
        elif self._current_state in ("pasted", "success", "unverified"):
            self.level_bar.hide()
            if old_state not in ("pasted", "success", "unverified") and self._visual_style == "kitty" and self._current_state != "unverified":
                self._play_meow()
        elif self._current_state in ("idle", "error", "cancelled"):
            self.level_bar.hide()

        self._sync_animation_timer()
        self.update()

    def _on_anim_tick(self):
        self._tick += 1

        prev_frame = getattr(self, "_cat_frame", None)
        prev_blinking = getattr(self, "_is_blinking", False)
        prev_audio = self._audio_level

        # Smooth audio decay
        self._audio_level = max(0.0, self._audio_level * 0.90)

        st = self._current_state
        is_active = st in ("listening", "recording", "processing", "transcribing", "validating", "pasted", "success")
        is_idle_rate = hasattr(self, "_anim_timer") and self._anim_timer.interval() > 50

        # Natural random eye blinking
        if st not in ("pasted", "success", "processing", "transcribing", "validating"):
            if not self._is_blinking:
                blink_chance = 0.08 if is_idle_rate else 0.018
                if random.random() < blink_chance:
                    self._is_blinking = True
                    self._blink_counter = 1 if is_idle_rate else 4
            else:
                self._blink_counter -= 1
                if self._blink_counter <= 0:
                    self._is_blinking = False

        # Kitty animation state machine
        if self._visual_style == "kitty":
            if getattr(self, "_reduced_motion", False):
                self._cat_frame = "sit_a"
                self._is_blinking = False
            else:
                if st in ("listening", "recording"):
                    # Knead/type paws responsive to microphone audio level
                    speed = max(1, int(3 - (self._audio_level * 2.2)))
                    if self._tick % speed == 0:
                        self._cat_knead_step = (self._cat_knead_step + 1) % 4
                        knead_frames = ["type_a", "type_b", "knead_a", "knead_b"]
                        self._cat_frame = knead_frames[self._cat_knead_step]
                elif st in ("processing", "transcribing", "validating"):
                    self._cat_frame = "sit_a"
                elif st in ("pasted", "success"):
                    self._cat_frame = "stretch" if (self._tick % 24 < 12) else "sit_a"
                else:
                    # Idle sitting with occasional tail flick and blinks
                    if self._is_blinking:
                        self._cat_frame = "blink"
                    else:
                        cycle = self._tick % 24 if is_idle_rate else self._tick % 120
                        threshold = 21 if is_idle_rate else 105
                        self._cat_frame = "sit_b" if cycle > threshold else "sit_a"

        # Determine whether repaint is necessary to avoid burning CPU on static frames
        needs_update = False
        if is_active:
            needs_update = True
        elif self._visual_style in ("kitty", "dog", "fox", "dino", "ghost", "bunny", "pikachu", "charmander", "gengar", "eevee"):
            if self._cat_frame != prev_frame or self._is_blinking != prev_blinking or self._audio_level > 0.01 or prev_audio > 0.01:
                needs_update = True
        elif self._toast_message:
            needs_update = True  # an expiring toast repaints itself when it clears
        else:
            if self._visual_style in ("pilot", "mascot"):
                elapsed_ms = self._elapsed_timer.elapsed() if hasattr(self, "_elapsed_timer") else (self._tick * 150.0)
                cycle = int(elapsed_ms) % 3500
                if cycle < 200:
                    needs_update = True
            elif self._audio_level > 0.01 or prev_audio > 0.01:
                needs_update = True

        if needs_update:
            self.update()

    # -------------------------------------------------------------
    # Mouse Interaction: Draggable anywhere & Single-Click Dictate
    # -------------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_start_pos = event.globalPosition().toPoint()
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._is_dragging = False
            event.accept()
        elif event.button() == Qt.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            curr_pos = event.globalPosition().toPoint()
            delta = (curr_pos - self._drag_start_pos).manhattanLength()
            if delta > QApplication.startDragDistance():
                self._is_dragging = True
                self.move(curr_pos - self._drag_offset)
                event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._is_dragging:
                self._is_dragging = False
                self._save_position()
                event.accept()
            elif getattr(self, "_suppress_next_release", False):
                self._suppress_next_release = False
                event.accept()
            else:
                # It was a deliberate single click! Toggle dictation
                self.toggle_requested.emit()
                event.accept()

    def set_visual_style(self, style: str):
        self._visual_style = style
        if style == "dog" and self._cat_palette not in ("shiba inu", "golden retriever", "corgi", "husky"):
            self._cat_palette = "shiba inu"
        elif style == "kitty" and self._cat_palette in ("shiba inu", "golden retriever", "corgi", "husky"):
            self._cat_palette = "orange tabby"
        self._cat_pixmap_cache.clear()
        self._custom_pixmap_cache.clear()
        self._apply_style_dimensions()
        if self._presentation_style == "edge":
            self.setFixedSize(*CompanionRenderer.get_preferred_size("signal_edge"))
        self._save_position()
        self.update()

    def toggle_visual_style(self):
        """Cycles appearance only if unlocked. Locked by default to prevent accidental changes."""
        if getattr(self, "_appearance_locked", True):
            print("[FloatingHUD] Appearance is locked. Use Companion Studio to select.")
            return
        styles = ["mascot", "kitty", "edge_line", "wave_bar"]
        try:
            idx = styles.index(self._visual_style)
        except ValueError:
            idx = 0
        next_style = styles[(idx + 1) % len(styles)]
        self.set_visual_style(next_style)

    def set_cat_palette(self, palette_name: str):
        if ps and palette_name in ps.PALETTES:
            self._cat_palette = palette_name
            self._cat_pixmap_cache.clear()
            self._save_position()
            self.update()

    def toggle_cat_sound(self):
        self._cat_sound = not self._cat_sound
        self._save_position()

    def mouseDoubleClickEvent(self, event):
        # Explicitly absorbed NO-OP: double-click NEVER changes appearance or re-toggles dictation!
        self._suppress_next_release = True
        event.accept()


    def _save_position(self):
        if self._presentation_style == "edge":
            return
        try:
            from engine.companion_store import get_companion_store
            store = get_companion_store()
            store.update({
                "hud_x": self.pos().x(),
                "hud_y": self.pos().y(),
                "selected_asset_id": self._visual_style,
                "cat_palette": self._cat_palette,
                "cat_sound": self._cat_sound,
                "appearance_locked": getattr(self, "_appearance_locked", True)
            })
        except Exception:
            pass
        try:
            from engine.config import load_config, save_config
            cfg = load_config()
            cfg["hud_x"] = self.pos().x()
            cfg["hud_y"] = self.pos().y()
            cfg["hud_style"] = self._visual_style
            cfg["cat_palette"] = self._cat_palette
            cfg["cat_sound"] = self._cat_sound
            save_config(cfg)
        except Exception:
            pass

    def closeEvent(self, event):
        if hasattr(self, "_anim_timer") and self._anim_timer.isActive():
            self._anim_timer.stop()
        super().closeEvent(event)


    def snap_to_corner(self, corner: str):
        screen = self.screen() or QApplication.primaryScreen()
        if not screen:
            return
        geom = screen.availableGeometry()
        pad = 20

        if corner == "bottom_right":
            x = geom.right() - self.width() - pad
            y = geom.bottom() - self.height() - pad
        elif corner == "bottom_left":
            x = geom.left() + pad
            y = geom.bottom() - self.height() - pad
        elif corner == "top_right":
            x = geom.right() - self.width() - pad
            y = geom.top() + pad
        elif corner == "top_left":
            x = geom.left() + pad
            y = geom.top() + pad
        elif corner == "left_edge":
            x = geom.left() + 6
            y = geom.center().y() - (self.height() // 2)
        elif corner == "right_edge":
            x = geom.right() - self.width() - 6
            y = geom.center().y() - (self.height() // 2)
        else:  # bottom_center
            x = geom.center().x() - (self.width() // 2)
            y = geom.bottom() - self.height() - pad

        self.move(x, y)
        self._save_position()

    def _show_context_menu(self, global_pos: QPoint):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #1E293B;
                color: #F8FAFC;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 18px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #38BDF8;
                color: #0F172A;
            }
        """)

        action_dash = menu.addAction("🚀 Open FlowPilot Dashboard...")
        action_dash.triggered.connect(self.dashboard_requested.emit)

        menu.addSeparator()

        if self._current_state in ("listening", "recording"):
            action_cancel = menu.addAction("Cancel Dictation")
            action_cancel.triggered.connect(self.cancel_requested.emit)
        else:
            action_toggle = menu.addAction("Start Dictation")
            action_toggle.triggered.connect(self.toggle_requested.emit)

        action_recopy = menu.addAction("Copy Last Dictation")
        action_recopy.triggered.connect(self.recopy_requested.emit)

        menu.addSeparator()

        # Appearance style submenu
        style_menu = menu.addMenu("Appearance Style...")
        style_menu.setStyleSheet(menu.styleSheet())
        act_signal = style_menu.addAction("🎙️ Signal Quiet Indicator")
        act_signal.triggered.connect(lambda: self.set_visual_style("signal"))
        act_mascot = style_menu.addAction("🤖 Pilot Robot Mascot")
        act_mascot.triggered.connect(lambda: self.set_visual_style("mascot"))
        act_seedling = style_menu.addAction("🌱 Seedling the Sprout")
        act_seedling.triggered.connect(lambda: self.set_visual_style("seedling"))
        act_kiki = style_menu.addAction("✉ Kiki the Scarf Courier (Prototype)")
        act_kiki.triggered.connect(lambda: self.set_visual_style("kiki"))
        act_nimbus = style_menu.addAction("☁️ Nimbus Cloud Sprite")
        act_nimbus.triggered.connect(lambda: self.set_visual_style("nimbus"))
        act_kitty = style_menu.addAction("🐾 Pixel Kitty (based on SondeR cat)")
        act_kitty.triggered.connect(lambda: self.set_visual_style("kitty"))
        act_dog = style_menu.addAction("🐶 Pixel Pup & Shiba")
        act_dog.triggered.connect(lambda: self.set_visual_style("dog"))
        act_edge = style_menu.addAction("📏 Edge Line")
        act_edge.triggered.connect(lambda: self.set_visual_style("edge_line"))
        act_waves = style_menu.addAction("🌊 Acoustic Wave Equalizer")
        act_waves.triggered.connect(lambda: self.set_visual_style("wave_bar"))

        if self._visual_style in ("kitty", "dog"):
            fur_menu = menu.addMenu("🐾 Fur Color & Breed...")
            fur_menu.setStyleSheet(menu.styleSheet())
            palettes = [
                ("Orange Tabby / Shiba", "orange tabby" if self._visual_style == "kitty" else "shiba inu"),
                ("Golden / Calico", "calico" if self._visual_style == "kitty" else "golden retriever"),
                ("Midnight Black", "black"),
                ("Classic Gray / Corgi", "gray" if self._visual_style == "kitty" else "corgi"),
                ("Siamese / Husky", "siamese" if self._visual_style == "kitty" else "husky"),
                ("Pastel Pink", "pink"),
                ("Snow White", "white"),
            ]
            for label, p_name in palettes:
                prefix = "✓ " if self._cat_palette == p_name else "   "
                act = fur_menu.addAction(f"{prefix}{label}")
                act.triggered.connect(lambda _, pn=p_name: self.set_cat_palette(pn))

            sound_text = "✓ 🔊 Kitty Sound Effects (Meow)" if self._cat_sound else "   🔇 Kitty Sound Effects (Meow)"
            act_sound = menu.addAction(sound_text)
            act_sound.triggered.connect(self.toggle_cat_sound)

        menu.addSeparator()

        # Snap to Corner submenu
        corner_menu = menu.addMenu("Move Companion to...")
        corner_menu.setStyleSheet(menu.styleSheet())
        corner_menu.addAction("Bottom-Right Corner", lambda: self.snap_to_corner("bottom_right"))
        corner_menu.addAction("Bottom-Left Corner", lambda: self.snap_to_corner("bottom_left"))
        corner_menu.addAction("Top-Right Corner", lambda: self.snap_to_corner("top_right"))
        corner_menu.addAction("Top-Left Corner", lambda: self.snap_to_corner("top_left"))
        corner_menu.addAction("Left Edge (Middle)", lambda: self.snap_to_corner("left_edge"))
        corner_menu.addAction("Right Edge (Middle)", lambda: self.snap_to_corner("right_edge"))
        corner_menu.addAction("Bottom-Center", lambda: self.snap_to_corner("bottom_center"))

        menu.addSeparator()

        action_studio = menu.addAction("🎨 Companion Studio...")
        action_studio.triggered.connect(self.studio_requested.emit)

        lock_label = "✓ 🔒 Appearance Locked" if getattr(self, "_appearance_locked", True) else "🔓 Lock Appearance"
        action_lock = menu.addAction(lock_label)
        def _toggle_lock():
            self._appearance_locked = not getattr(self, "_appearance_locked", True)
            self._save_position()
        action_lock.triggered.connect(_toggle_lock)

        action_settings = menu.addAction("Settings & History")
        action_settings.triggered.connect(self.settings_requested.emit)

        action_quit = menu.addAction("Exit FlowPilot")
        action_quit.triggered.connect(self.quit_requested.emit)

        menu.exec(global_pos)

    # -------------------------------------------------------------
    # Procedural 60 FPS Mascot Rendering
    # -------------------------------------------------------------
    def _draw_toast_overlay(self, p: QPainter, w: int, h: int):
        if not getattr(self, "_toast_message", None):
            return
        toast_text = self._toast_message
        font = QFont("Segoe UI", 8, QFont.Bold)
        p.setFont(font)
        fm = QFontMetrics(font)
        text_w = min(float(w - 4), float(fm.horizontalAdvance(toast_text) + 14))
        toast_rect = QRectF((w - text_w) / 2.0, max(2.0, float(h - 22)), text_w, 20.0)
        p.setBrush(QColor(17, 24, 39, 235))
        p.setPen(QColor(16, 185, 129))
        p.drawRoundedRect(toast_rect, 8.0, 8.0)
        p.setPen(QColor(249, 250, 251))
        p.drawText(toast_rect, Qt.AlignCenter, toast_text)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        st = self._current_state
        render_style = "signal_edge" if self._presentation_style == "edge" else self._visual_style

        # Branch Custom: User-Created Emoji, Image, or Sprite Companion
        if render_style not in ("kitty", "dog", "fox", "dino", "ghost", "bunny", "pikachu", "charmander", "gengar", "eevee", "edge_line", "signal_edge", "wave_bar", "signal", "mascot", "pilot", "seedling", "nimbus", "kiki"):
            self._paint_custom_companion(p, w, h, st)
            self._draw_toast_overlay(p, w, h)
            p.end()
            return

        # Branch K: SondeR-Cat Pixel Kitty, Dog & Retro Companions
        if render_style in ("kitty", "dog", "fox", "dino", "ghost", "bunny", "pikachu", "charmander", "gengar", "eevee"):
            self._paint_kitty(p, w, h, st)
            self._draw_toast_overlay(p, w, h)
            p.end()
            return

        # Core Unified Styles: Signal (Capsule / Soundwave), Edge Line, and Pilot Robot Courier
        bounds = QRectF(0, 0, w, h)
        elapsed_ms = self._elapsed_timer.elapsed() if hasattr(self, "_elapsed_timer") else (self._tick * 33.0)
        dpr = self.devicePixelRatioF() if hasattr(self, "devicePixelRatioF") else 1.0

        CompanionRenderer.render(
            painter=p,
            bounds=bounds,
            style=render_style,
            state=st,
            elapsed_ms=elapsed_ms,
            audio_level=self._audio_level,
            palette=self._cat_palette,
            reduced_motion=getattr(self, "_reduced_motion", False),
            device_pixel_ratio=dpr,
            is_preview=False,
            state_elapsed_ms=self._state_timer.elapsed()
        )
        self._draw_toast_overlay(p, w, h)
        p.end()
        return

    def _paint_kitty(self, p: QPainter, w: int, h: int, st: str):
        if not ps:
            return

        scale = 3
        # 1. Reactive Aura / Glow behind the cat
        if st in ("listening", "recording"):
            pulse_rad = 34.0 + (self._audio_level * 10.0) + math.sin(self._tick * 0.45) * 2.5
            glow_grad = QRadialGradient(w / 2.0, h / 2.0, pulse_rad)
            glow_grad.setColorAt(0.0, QColor(56, 189, 248, 110))
            glow_grad.setColorAt(0.7, QColor(168, 85, 247, 35))
            glow_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(glow_grad))
            p.drawEllipse(QPoint(int(w / 2.0), int(h / 2.0)), int(pulse_rad), int(pulse_rad))

            # Sound radiating arcs above ears
            p.setPen(QPen(QColor(56, 189, 248, 200), 1.8, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            arc_offset = math.sin(self._tick * 0.5) * 2.0
            p.drawArc(int(w / 2.0 - 18), int(4 + arc_offset), 36, 14, 45 * 16, 90 * 16)

        elif st in ("pasted", "success"):
            glow_grad = QRadialGradient(w / 2.0, h / 2.0, 36.0)
            glow_grad.setColorAt(0.0, QColor(16, 185, 129, 120))
            glow_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(glow_grad))
            p.drawEllipse(QPoint(int(w / 2.0), int(h / 2.0)), 36, 36)

        elif st in ("processing", "transcribing", "validating"):
            glow_grad = QRadialGradient(w / 2.0, h / 2.0, 34.0)
            glow_grad.setColorAt(0.0, QColor(245, 158, 11, 100))
            glow_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(glow_grad))
            p.drawEllipse(QPoint(int(w / 2.0), int(h / 2.0)), 34, 34)

        # 2. Base Pet Pixel Art from Cache
        is_dog = (self._visual_style == "dog")
        is_retro = (self._visual_style in ("fox", "dino", "ghost", "bunny", "pikachu", "charmander", "gengar", "eevee"))
        if is_dog:
            pet_pal = self._cat_palette if self._cat_palette in ("shiba inu", "golden retriever", "corgi", "husky") else "shiba inu"
            frame_name = "dog_sit_b" if self._cat_frame in ("sit_b", "wag") else "dog_sit_a"
            grid = ps.FRAMES.get(frame_name, getattr(ps, "DOG_SIT_A", ps.SIT_A))
            pal = ps.PALETTES.get(pet_pal, ps.PALETTES.get("shiba inu", ps.PALETTES["orange tabby"]))
        elif is_retro:
            aliases = {"pikachu": "fox", "charmander": "dino", "gengar": "ghost", "eevee": "bunny"}
            norm_name = aliases.get(self._visual_style, self._visual_style)
            pet_pal = norm_name
            is_action = self._cat_frame in ("sit_b", "wag", "type_a", "type_b", "knead_a", "knead_b", "stretch") or (st in ("listening", "recording", "pasted", "success"))
            if norm_name == "dino":
                frame_name = "dino_flame" if is_action else "dino_idle"
            elif norm_name == "ghost":
                frame_name = "ghost_glow" if is_action else "ghost_idle"
            else:
                frame_name = f"{norm_name}_wag" if is_action else f"{norm_name}_idle"
            grid = ps.FRAMES.get(frame_name, getattr(ps, f"{norm_name.upper()}_IDLE", ps.SIT_A))
            pal = ps.PALETTES.get(pet_pal, ps.PALETTES.get("fox", ps.PALETTES["orange tabby"]))
        else:
            pet_pal = self._cat_palette
            frame_name = self._cat_frame
            grid = ps.FRAMES.get(frame_name, ps.SIT_A)
            pal = ps.PALETTES.get(pet_pal, ps.PALETTES["orange tabby"])

        cache_key = (self._visual_style, frame_name, pet_pal, self._cat_flip)
        pix = self._cat_pixmap_cache.get(cache_key)
        if pix is None:
            img = ps.render_frame(grid, pal, scale=scale, flip=self._cat_flip, halo=True)
            pix = QPixmap.fromImage(img)
            self._cat_pixmap_cache[cache_key] = pix

        p.drawPixmap(0, 0, pix)

        # 3. Dynamic Interactive Pupils
        pal = ps.PALETTES.get(self._cat_palette, ps.PALETTES["orange tabby"])
        eye_cells = ps.EYE_CELLS.get(self._cat_frame, [])
        if eye_cells and self._cat_frame != "blink":
            pw = 2 * scale  # 6 px
            pupil_color = QColor(pal.get("P", "#2C3138"))

            if st in ("listening", "recording"):
                pupil_color = QColor("#0284C7")
                # Dilate slightly with audio level
                pw = int(pw + (self._audio_level * 1.5))
            elif st in ("processing", "transcribing", "validating"):
                pupil_color = QColor("#F59E0B")
            elif st in ("pasted", "success"):
                pupil_color = QColor("#10B981")

            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(pupil_color))
            for (ex, ey) in eye_cells:
                bx = ex * scale + (ps.EYE_W * scale - pw) // 2
                by = ey * scale + (ps.EYE_H * scale - pw) // 2 + scale // 3
                p.fillRect(bx, by, pw, pw, pupil_color)

                # Specular sparkle highlight
                p.fillRect(bx + scale, by, scale, scale, QColor("#FFFFFF"))

        # 4. Floating Pixel Hearts on confirmed pasted / success
        if st in ("pasted", "success") and not getattr(self, "_is_unverified", False):
            phase = (self._tick * 2) % 36
            hy = 20 - phase
            alpha = max(0, min(255, 255 - int(phase * 6.5)))
            heart_col = QColor(244, 63, 94, alpha)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(heart_col))

            # Draw a cute chunky pixel heart near cat's head
            hx = int(w / 2.0 + 8)
            # Row 0: .##.##.
            p.fillRect(hx + 2, hy, 4, 2, heart_col)
            p.fillRect(hx + 8, hy, 4, 2, heart_col)
            # Row 1: #######
            p.fillRect(hx, hy + 2, 14, 2, heart_col)
            # Row 2: .#####.
            p.fillRect(hx + 2, hy + 4, 10, 2, heart_col)
            # Row 3: ..###..
            p.fillRect(hx + 4, hy + 6, 6, 2, heart_col)
            # Row 4: ...#...
            p.fillRect(hx + 6, hy + 8, 2, 2, heart_col)

    def _paint_custom_companion(self, p: QPainter, w: int, h: int, st: str):
        cx = w / 2.0
        cy = h / 2.0
        p.save()
        p.translate(cx, cy)

        # Apply motion presets if not reduced_motion
        if not getattr(self, "_reduced_motion", False):
            t = self._tick * 0.08
            preset = getattr(self, "_motion_preset", "gentle_bob")
            if preset == "gentle_bob":
                p.translate(0, 3.5 * math.sin(t))
            elif preset == "tiny_tilt":
                p.rotate(4.5 * math.sin(t))
            elif preset == "breathe":
                scale = 1.0 + 0.035 * math.sin(t)
                p.scale(scale, scale)
            elif preset == "audio_pulse" and st in ("listening", "recording"):
                scale = 1.0 + (self._audio_level * 0.14)
                p.scale(scale, scale)
            elif preset == "celebration" and st in ("pasted", "success"):
                jump = -abs(7.0 * math.sin(t * 1.5))
                p.translate(0, jump)

        try:
            from engine.companion_assets import CompanionAssetManager, resolve_frame_for_state
            mgr = CompanionAssetManager()
            comp = mgr.get_companion_by_id(self._visual_style)
            if comp:
                c_type = comp.get("type")
                if c_type == "emoji":
                    emoji_char = comp.get("emoji", "🌟")
                    font = QFont("Segoe UI Emoji", 32)
                    font.setStyleStrategy(QFont.PreferAntialias)
                    p.setFont(font)
                    p.setPen(QColor("#FFFFFF"))
                    p.drawText(QRectF(-36, -36, 72, 72), Qt.AlignCenter, emoji_char)
                elif c_type in ("image", "spritesheet"):
                    comp_dir = comp.get("directory")
                    frames = comp.get("frames", [])
                    if frames and isinstance(frames, list) and len(frames) > 0:
                        frame_idx = resolve_frame_for_state(
                            comp,
                            st,
                            tick=self._tick,
                            num_frames=len(frames),
                            reduced_motion=getattr(self, "_reduced_motion", False)
                        )
                        img_name = frames[frame_idx]
                    else:
                        img_name = comp.get("image_file", "sprite.png")

                    if comp_dir:
                        img_path = Path(comp_dir) / img_name
                        if img_path.exists():
                            pix = self._custom_pixmap_cache.get(str(img_path))
                            if not pix:
                                pix = QPixmap(str(img_path))
                                if not pix.isNull():
                                    self._custom_pixmap_cache[str(img_path)] = pix
                            if pix and not pix.isNull():
                                scaled = pix.scaled(58, 58, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                                p.drawPixmap(int(-scaled.width() / 2), int(-scaled.height() / 2), scaled)

            else:
                font = QFont("Segoe UI", 12, QFont.Bold)
                p.setFont(font)
                p.setPen(QColor("#38BDF8"))
                p.drawText(QRectF(-30, -15, 60, 30), Qt.AlignCenter, "🌟")
        except Exception:
            pass

        p.restore()
