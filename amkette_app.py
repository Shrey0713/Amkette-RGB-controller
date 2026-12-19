import customtkinter as ctk
from tkinter import colorchooser
import hid
import time
import threading
import json
import os

# --- Hardware Configuration ---
VID = 0x04F3
REPORT_ID = 0x06

# (mode_id, supports_brightness, supports_speed, supports_direction)
MODES = {
    "Off":              (0, False, False, False),
    "Rainbow Flow":     (1, False, True,  True),
    "Breathing":        (2, False, True,  False),
    "Static (Steady)":  (3, True,  False, False),
    "Neon":             (4, False, True,  False),
    "Marquee":          (5, False, True,  False),
    "Rainbow Steady":   (6, True,  False, False),
    "Wave":             (7, False, True,  False),
}

# --- Settings Persistence ---
# Saves to your user home folder to avoid OneDrive/Permission issues
CONFIG_PATH = os.path.expanduser("~/.amkette_rgb_config.json")

def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r") as f:
                return json.load(f)
        except Exception:
            pass
    # Default fallback
    return {"color": [0, 255, 255], "mode": "Static (Steady)"}

def save_config(color, mode):
    try:
        with open(CONFIG_PATH, "w") as f:
            json.dump({"color": list(color), "mode": mode}, f)
    except Exception as e:
        print(f"Could not save settings: {e}")


class AmketteHID:
    def __init__(self):
        self.device = None
        self.seq = 1
        self.is_connected = False
        self.info = "Not connected"

    def connect(self):
        candidates = [d for d in hid.enumerate(VID, 0) if d["vendor_id"] == VID]
        if not candidates:
            self.is_connected = False
            self.info = "No Amkette device found (use 2.4G dongle or USB-C, not BT)"
            return self.info

        candidates.sort(key=lambda d: d.get("usage_page", 0x01) == 0x01)

        for d in candidates:
            try:
                dev = hid.device()
                dev.open_path(d["path"])
                dev.set_nonblocking(False)
                dev.get_feature_report(5, 64)
                self.device = dev
                self.is_connected = True
                self.info = (f"Connected: {d.get('product_string','?')} "
                             f"| iface {d.get('interface_number')} "
                             f"| usage 0x{d.get('usage_page',0):04X}")
                return self.info
            except Exception:
                continue

        self.is_connected = False
        self.info = "Device found but no RGB interface responded"
        return self.info

    def _packet(self, cmd, payload):
        base = [cmd, self.seq, 0x01]
        self.seq = (self.seq + 1) % 256
        base.extend(payload)
        while len(base) < 30:
            base.append(0xFF)
        base.insert(3, (REPORT_ID + sum(base)) & 0xFF)
        return bytes([REPORT_ID] + base)

    def send(self, cmd, payload):
        if not self.is_connected:
            raise Exception("Not connected")
        self.device.send_feature_report(self._packet(cmd, payload))
        time.sleep(0.1)

    def apply_rgb(self, r, g, b, mode_name):
        mid, has_bright, has_speed, has_dir = MODES[mode_name]

        color_payload = [r, g, b] * 8
        self.send(0x03, color_payload)

        bright = 4 if has_bright else 0
        speed  = 2 if has_speed  else 0
        mode_byte = (bright << 4) | speed
        direction = 0 if has_dir else 0

        self.send(0x06, [0xFF, mid, mode_byte, direction])

    def close(self):
        if self.device:
            self.device.close()
            self.device = None
        self.is_connected = False


class RGBApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Amkette XS Flow+ RGB Controller")
        self.geometry("400x380")
        self.resizable(False, False)
        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme("blue")

        self.hid = AmketteHID()
        
        # Load saved settings
        saved_settings = load_config()
        self.current_color = tuple(saved_settings["color"])
        saved_mode = saved_settings["mode"] if saved_settings["mode"] in MODES else "Static (Steady)"

        # UI Elements
        ctk.CTkLabel(self, text="Mouse RGB Controller",
                     font=ctk.CTkFont(size=20, weight="bold")).pack(pady=(20, 10))
        
        self.preview = ctk.CTkFrame(self, width=100, height=100)
        self.preview.pack(pady=10)
        
        # Apply loaded color to UI
        r, g, b = self.current_color
        hex_color = f"#{r:02x}{g:02x}{b:02x}"
        self.preview.configure(fg_color=hex_color)

        ctk.CTkButton(self, text="Pick Custom Color",
                      command=self.pick_color, width=200).pack(pady=5)
                      
        self.mode_var = ctk.StringVar(value=saved_mode)
        ctk.CTkOptionMenu(self, variable=self.mode_var,
                          values=list(MODES.keys()), width=200).pack(pady=10)
                          
        ctk.CTkButton(self, text="Apply to Mouse", command=self.apply_settings,
                      fg_color="#28a745", hover_color="#218838", width=200).pack(pady=10)
                      
        self.status = ctk.CTkLabel(self, text="Status: Ready",
                                   text_color="gray", wraplength=360)
        self.status.pack(pady=(10, 20))

    def pick_color(self):
        c = colorchooser.askcolor(title="Choose RGB Color")
        if c[0]:
            self.current_color = tuple(int(x) for x in c[0])
            self.preview.configure(fg_color=c[1])

    def apply_settings(self):
        self.status.configure(text="Status: Working...", text_color="orange")
        self.update()
        threading.Thread(target=self._send, daemon=True).start()

    def _send(self):
        try:
            if not self.hid.is_connected:
                msg = self.hid.connect()
                if not self.hid.is_connected:
                    self.status.configure(text=f"Status: {msg}", text_color="red")
                    return
            
            self.hid.apply_rgb(*self.current_color, self.mode_var.get())
            
            # Save the settings to disk after a successful apply!
            save_config(self.current_color, self.mode_var.get())
            
            self.status.configure(
                text=f"Status: {self.hid.info}\nApplied {self.mode_var.get()}!",
                text_color="#28a745")
        except Exception as e:
            self.status.configure(text=f"Status: Error - {e}", text_color="red")

    def on_closing(self):
        self.hid.close()
        self.destroy()


if __name__ == "__main__":
    app = RGBApp()
    app.protocol("WM_DELETE_WINDOW", app.on_closing)
    app.mainloop()