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
import requests  # Добавлено для POST-запросов на сервер
import cv2  # Добавлено для захвата видео

from ui_components import CellFrame, CameraDialog, clean_config_data, open_ufanet_map, compact_grid, save_config, ui_main_render, resource_path
from auth import IntroWindow, ChangePasswordWindow  # Добавлен импорт для IntroWindow


# Настройка logging в файл
logging.basicConfig(filename='app.log', level=logging.ERROR, force=True)
logger = logging.getLogger(__name__)

class MainApp(tk.Tk):
    def __init__(self):
        super().__init__()

        # Установка иконки окна
        self.iconbitmap(resource_path("resource/eye.ico"))
        
        # Загрузка оригинальных изображений заглушек
        self.original_nocam_image = Image.open(resource_path("resource/nocam.png"))
        self.original_noconnect_image = Image.open(resource_path("resource/noconnect.png"))
        # Инициальные PhotoImage (без ресайза или с дефолтным, но update_frames обработает)
        self.nocam_photo = ImageTk.PhotoImage(self.original_nocam_image)
        self.noconnect_photo = ImageTk.PhotoImage(self.original_noconnect_image)

        self.config = None  # Инициализируем config, будет установлен в IntroWindow
        
        # Добавлено для ролей: переменная для хранения роли (по умолчанию None)
        self.user_role = None  # Добавлено для ролей
        
        self.withdraw()  # Скрываем основное окно до авторизации
    
        self.intro_window = IntroWindow(self)
        self.intro_window.grab_set()
        self.intro_window.deiconify()
        self.intro_window.focus_set()
        self.intro_window.password_entry.focus_set()

        ui_main_render(self)
        
    def save_config(self):
        import logging
        logger = logging.getLogger(__name__)
        try:
            with open("config.json", "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
            logger.info(f"[{time.strftime('%H:%M:%S')}] Config saved to config.json.")
        except Exception as e:
            logger.error(f"[{time.strftime('%H:%M:%S')}] Error saving config: {str(e)}")
            messagebox.showerror("Ошибка", "Не удалось сохранить конфигурацию")

    def _open_password_window(self):
        import logging
        logger = logging.getLogger(__name__)
        logger.info(f"[{time.strftime('%H:%M:%S')}] Opening ChangePasswordWindow from MainApp")
        
        ### ДОБАВЛЕНО ДЛЯ ЗАМЕДЛЕНИЯ: Отменяем обновление и устанавливаем медленный период
        if self.update_frames_id:
            self.after_cancel(self.update_frames_id)
            self.update_frames_id = None  # Явно сбрасываем, чтобы избежать утечек
        self.set_frame_rate(5000)  # Замедляем до 5 секунд
        logger.info(f"[{time.strftime('%H:%M:%S')}] Frame rate slowed down to 5000ms for ChangePasswordWindow")
        ### КОНЕЦ ДОБАВЛЕНОГО
                
        change_window = ChangePasswordWindow(self, require_change=False)  # Родитель — self (MainApp)
        change_window.deiconify()  # Явно показываем окно
        change_window.focus_set()  # Устанавливаем фокус
        change_window.grab_set()  # Захватываем фокус для модальности
        logger.info(f"[{time.strftime('%H:%M:%S')}] ChangePasswordWindow created and displayed")
        self.wait_window(change_window)  # Ждём закрытия окна
        
        ### ДОБАВЛЕНО ДЛЯ ЗАМЕДЛЕНИЯ: Восстанавливаем исходный период и перезапускаем обновление
        self.set_frame_rate(self.original_period)  # Восстанавливаем исходный period
        if self.update_frames_id is None:
            self.update_frames_id = self.after(self.period, self.update_frames)  # Перезапускаем цикл обновления
        logger.info(f"[{time.strftime('%H:%M:%S')}] Frame rate restored to {self.original_period}ms after ChangePasswordWindow")
        ### КОНЕЦ ДОБАВЛЕНОГО
        
        logger.info(f"[{time.strftime('%H:%M:%S')}] ChangePasswordWindow closed, success={change_window.success}")                
        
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
        
        # Инициализация ячеек
        current_group = next((g for g in self.groups if g.get("current", False)), self.groups[0] if self.groups else {})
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
        
        # Добавлено: получение web_server_url из config
        self.web_server_url = self.config.get("web_server_url", "http://localhost:5000")
        
        # Добавлено: инициализация захватов видео с сервера
        self.captures = [cv2.VideoCapture(f"{self.web_server_url}/stream/cam{i+1}") for i in range(9)]
        
        # Отправляем текущую группу на сервер
        self.send_urls_to_server()
        
        self.update_frames()
        
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        
        # прячем окно авторизации показываем основное окно
        self.intro_window.withdraw()
        self.intro_window.grab_release()
        self.deiconify()
        
        # Добавлено для ролей: скрытие элементов для пользователя
        if self.user_role == "Пользователь":  # Добавлено для ролей
            logger.info(f"[{time.strftime('%H:%M:%S')}] User role detected: hiding admin controls")  # Добавлено для ролей
            self.top_frame.pack_forget()  # Скрываем фрейм с кнопками над деревом  # Добавлено для ролей
            self.edit_structure_button.pack_forget()  # Скрываем кнопку под деревом  # Добавлено для ролей
            # Опционально: сообщение для пользователя (Вариант 3)
            # messagebox.showinfo("Информация", "Вы вошли как Пользователь. Редактирование недоступно.")  # Добавлено для ролей (закомментировано, если не нужно)
        else:  # Добавлено для ролей
            logger.info(f"[{time.strftime('%H:%M:%S')}] Admin role detected: showing all controls")  # Добавлено для ролей
        
    def on_resize(self, event):
            # Debounce: отменяем предыдущий вызов и планируем новый
            if self.resize_id:
                self.after_cancel(self.resize_id)
            self.resize_id = self.after(200, lambda: self._delayed_on_resize(event))
            
    def _delayed_on_resize(self, event):
        self.resize_id = None
        screen_width = self.winfo_width()
        screen_height = self.winfo_height()
        new_cell_width = (screen_width - 10 - 300) // 3
        new_cell_height = (screen_height - 15) // 3
        if new_cell_width != self.prev_cell_width or new_cell_height != self.prev_cell_height:
            self.cell_width = new_cell_width
            self.cell_height = new_cell_height
            self.prev_cell_width = new_cell_width
            self.prev_cell_height = new_cell_height
            # Обновляем конфигурацию ячеек
            for cell in self.cells:
                cell.config(width=self.cell_width, height=self.cell_height)
            # Отменяем текущий update и планируем новый
            if self.update_frames_id:
                self.after_cancel(self.update_frames_id)
            self.update_frames()

    def show_tooltip(self, event, button_key):
        if self.tooltip_texts[button_key] == '':
            return
        self.hide_tooltip()  # Уничтож