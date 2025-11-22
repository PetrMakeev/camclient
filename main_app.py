import sys
import os
import logging
import time
import json
import numpy as np
import re
import io
import tkinter as tk
from tkinter import ttk, Button
from tkinter.font import Font
from tkinter import ttk, messagebox, Toplevel, Label, Entry, Button
from PIL import Image, ImageTk

from ui_components import (
    CellFrame, CameraDialog, clean_config_data, open_ufanet_map,
    compact_grid, save_config, ui_main_render, resource_path,
    add_camera, edit_camera, delete_camera, edit_group
)
from auth import IntroWindow, ChangePasswordWindow

logging.basicConfig(filename='app.log', level=logging.ERROR, force=True)
logger = logging.getLogger(__name__)

class MainApp(tk.Tk):
    def __init__(self):
        super().__init__()

        self.iconbitmap(resource_path("resource/eye.ico"))

        self.original_nocam_image = Image.open(resource_path("resource/nocam.png"))
        self.original_noconnect_image = Image.open(resource_path("resource/noconnect.png"))
        self.nocam_photo = ImageTk.PhotoImage(self.original_nocam_image)
        self.noconnect_photo = ImageTk.PhotoImage(self.original_noconnect_image)

        self.config = None
        self.user_role = None

        self.withdraw()

        self.intro_window = IntroWindow(self)
        self.intro_window.grab_set()
        self.intro_window.deiconify()
        self.intro_window.focus_set()
        self.intro_window.password_entry.focus_set()

        ui_main_render(self)

    def save_config(self):
        try:
            with open("config.json", "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
            logger.info(f"[{time.strftime('%H:%M:%S')}] Config saved to config.json.")
        except Exception as e:
            logger.error(f"[{time.strftime('%H:%M:%S')}] Error saving config: {str(e)}")
            messagebox.showerror("Ошибка", "Не удалось сохранить конфигурацию")

    def _open_password_window(self):
        logger.info(f"[{time.strftime('%H:%M:%S')}] Opening ChangePasswordWindow from MainApp")
        if hasattr(self, "update_frames_id") and self.update_frames_id:
            self.after_cancel(self.update_frames_id)
            self.update_frames_id = None
        self.set_frame_rate(5000)

        change_window = ChangePasswordWindow(self, require_change=False)
        change_window.deiconify()
        change_window.focus_set()
        change_window.grab_set()
        self.wait_window(change_window)

        self.set_frame_rate(self.original_period)
        if self.update_frames_id is None:
            self.update_frames_id = self.after(self.period, self.update_frames)

    def setup_app(self):
        self.cells = []
        for i in range(3):
            for j in range(3):
                cell = CellFrame(self.camera_frame, i * 3 + j)
                cell.grid(row=i, column=j, sticky="nsew")
                cell.config(width=self.cell_width, height=self.cell_height)
                self.cells.append(cell)
                self.camera_frame.rowconfigure(i, weight=1)
                self.camera_frame.columnconfigure(j, weight=1)

        current_group = next((g for g in self.groups if g.get("current", False)),
                             self.groups[0] if self.groups else {})
        current_grid = current_group.get("grid", [None] * 9)
        for i in range(9):
            link = current_grid[i] if i < len(current_grid) else None
            if link:
                for cam in self.cams:
                    if cam["link"] == link:
                        self.cells[i].cam = cam
                        break
            else:
                self.cells[i].cam = None
            self.cells[i].update_display()

        self.update_frames()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.intro_window.withdraw()
        self.intro_window.grab_release()
        self.deiconify()

        if self.user_role == "Пользователь":
            logger.info(f"[{time.strftime('%H:%M:%S')}] User role: hiding admin controls")
            self.top_frame.pack_forget()
            self.edit_structure_button.pack_forget()
        else:
            logger.info(f"[{time.strftime('%H:%M:%S')}] Admin role: all controls visible")

    def on_resize(self, event):
        if hasattr(self, "resize_id") and self.resize_id:
            self.after_cancel(self.resize_id)
        self.resize_id = self.after(200, lambda: self._delayed_on_resize(event))

    def _delayed_on_resize(self, event):
        self.resize_id = None
        screen_width = self.winfo_width()
        screen_height = self.winfo_height()
        new_cell_width = (screen_width - 10 - 300) // 3
        new_cell_height = (screen_height - 15) // 3
        if new_cell_width != self.prev_cell_width or new_cell_height != self.prev_cell_height:
            self.prev_cell_width = new_cell_width
            self.prev_cell_height = new_cell_height
            for cell in self.cells:
                cell.config(width=new_cell_width, height=new_cell_height)
            if hasattr(self, "update_frames_id") and self.update_frames_id:
                self.after_cancel(self.update_frames_id)
            self.update_frames()

    def show_tooltip(self, event, button_key):
        if self.tooltip_texts[button_key] == '':
            return
        self.hide_tooltip()
        widget = event.widget
        x = widget.winfo_rootx() + widget.winfo_width() // 2
        y = widget.winfo_rooty() + 30
        self.tooltip = Toplevel(self)
        self.tooltip.wm_overrideredirect(True)
        self.tooltip.wm_geometry(f"+{x}+{y}")
        label = Label(
            self.tooltip,
            text=self.tooltip_texts[button_key],
            font=("Arial", 10),
            background="white",
            foreground="black",
            borderwidth=1,
            relief="solid",
            padx=5,
            pady=2
        )
        label.pack()

    def hide_tooltip(self, event=None):
        if hasattr(self, "tooltip") and self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None

    def open_modal(self, cell_index):
        if self.cells[cell_index].cam is None:
            return
        if hasattr(self, "modal_window") and self.modal_window:
            self.close_modal()
        cam = self.cells[cell_index].cam
        self.modal_cell_index = cell_index
        self.full_update = False
        modal = Toplevel(self)
        modal.title(cam["street"])
        new_width = max(200, self.winfo_width() - 100)
        new_height = max(200, self.winfo_height() - 100)
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        x = (screen_width - new_width) // 2
        y = (screen_height - new_height) // 2
        modal.geometry(f"{new_width}x{new_height}+{x}+{y}")
        modal.transient(self)
        modal.grab_set()
        modal.focus_set()
        modal.bind("<Escape>", lambda e: self.close_modal())
        modal_frame = tk.Frame(modal)
        modal_frame.pack(expand=True, fill=tk.BOTH)
        self.modal_name_label = Label(modal_frame, text=cam["street"], font=Font(family="Arial", size=14, weight="bold"))
        self.modal_name_label.pack(pady=5)
        self.modal_image_label = Label(modal_frame)
        self.modal_image_label.pack(expand=True, fill=tk.BOTH)
        self.modal_window = modal
        self.update_frames()

    def close_modal(self, event=None):
        if hasattr(self, "modal_window") and self.modal_window:
            self.modal_window.destroy()
            self.modal_window = None
            self.modal_image_label = None
            self.full_update = True
            self.update_frames()

    def update_frames(self):
        for cell in self.cells:
            target_width = cell.image_label.winfo_width()
            target_height = cell.image_label.winfo_height()
            if target_width <= 1 or target_height <= 1:
                target_width = self.cell_width
                target_height = self.cell_height - 30

            if cell.cam:
                img = self.original_noconnect_image.resize((target_width, target_height), Image.LANCZOS)
            else:
                img = self.original_nocam_image.resize((target_width, target_height), Image.LANCZOS)

            cell.photo = ImageTk.PhotoImage(img)
            cell.image_label.config(image=cell.photo)

            if hasattr(self, "modal_cell_index") and cell.index == self.modal_cell_index and hasattr(self, "modal_image_label") and self.modal_image_label:
                modal_w = self.modal_image_label.winfo_width()
                modal_h = self.modal_image_label.winfo_height()
                if modal_w > 1 and modal_h > 1:
                    modal_img = self.original_noconnect_image.resize((modal_w, modal_h), Image.LANCZOS)
                    self.modal_photo = ImageTk.PhotoImage(modal_img)
                    self.modal_image_label.config(image=self.modal_photo)

        self.update_frames_id = self.after(self.period, self.update_frames)

    def load_current_group_to_cells(self):
        current_group = next((g for g in self.groups if g.get("current", False)), None)
        if not current_group:
            return
        current_grid = current_group.get("grid", [None] * 9)
        for i in range(9):
            link = current_grid[i] if i < len(current_grid) else None
            self.cells[i].cam = None
            if link:
                for cam in self.cams:
                    if cam["link"] == link:
                        self.cells[i].cam = cam
                        break
            self.cells[i].update_display()
        self.update_frames()

    def on_close(self):
        if hasattr(self, "modal_window") and self.modal_window:
            self.close_modal()
        if hasattr(self, "update_frames_id") and self.update_frames_id:
            self.after_cancel(self.update_frames_id)
        self.destroy()