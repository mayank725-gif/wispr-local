"""Standalone Windows Setup Installer for Wispr Local."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
import zipfile


def get_bundle_zip() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent / "dist"))
    return base / "WisprLocal-Windows.zip"


def create_desktop_shortcut(target_exe: Path) -> None:
    desktop = Path(os.environ.get("USERPROFILE", Path.home())) / "Desktop"
    lnk = desktop / "Wispr Local.lnk"
    ps = (
        f'$s=(New-Object -COM WScript.Shell).CreateShortcut("{lnk}");'
        f'$s.TargetPath="{target_exe}";'
        f'$s.WorkingDirectory="{target_exe.parent}";'
        f'$s.Save()'
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


class SetupWindow(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Wispr Local Setup")
        self.geometry("460x240")
        self.resizable(False, False)
        self.configure(bg="#0F1117")

        self.install_dir = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / "WisprLocal"

        tk.Label(
            self,
            text="Wispr Local Installer",
            font=("Segoe UI", 16, "bold"),
            fg="#F8FAFC",
            bg="#0F1117",
        ).pack(pady=(22, 4))

        tk.Label(
            self,
            text=f"Install folder: {self.install_dir}",
            font=("Segoe UI", 9),
            fg="#94A3B8",
            bg="#0F1117",
        ).pack(pady=(0, 14))

        self.status_var = tk.StringVar(value="Click Install to set up Wispr Local on this PC.")
        tk.Label(
            self,
            textvariable=self.status_var,
            font=("Segoe UI", 10),
            fg="#E2E8F0",
            bg="#0F1117",
        ).pack(pady=(0, 10))

        self.progress = ttk.Progressbar(self, mode="determinate", length=380)
        self.progress.pack(pady=(0, 18))

        self.install_btn = tk.Button(
            self,
            text="Install & Launch",
            font=("Segoe UI", 10, "bold"),
            bg="#22D3EE",
            fg="#0F172A",
            activebackground="#38BDF8",
            relief="flat",
            padx=20,
            pady=8,
            command=self.start_install,
        )
        self.install_btn.pack()

    def start_install(self) -> None:
        self.install_btn.config(state="disabled")
        threading.Thread(target=self._run_install, daemon=True).start()

    def _run_install(self) -> None:
        try:
            zip_path = get_bundle_zip()
            if not zip_path.exists():
                raise FileNotFoundError(f"Installer payload not found: {zip_path}")

            self.after(0, lambda: self.status_var.set("Stopping running Wispr Local..."))
            subprocess.run(
                ["taskkill", "/F", "/IM", "WisprLocal.exe"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            time.sleep(0.6)

            self.after(0, lambda: self.status_var.set("Preparing install directory..."))
            if self.install_dir.exists():
                shutil.rmtree(self.install_dir, ignore_errors=True)
            self.install_dir.parent.mkdir(parents=True, exist_ok=True)

            with zipfile.ZipFile(zip_path, "r") as zf:
                members = zf.infolist()
                total = max(1, len(members))
                for idx, member in enumerate(members, 1):
                    # Strip leading "WisprLocal/" folder inside zip if present
                    rel = Path(member.filename)
                    parts = rel.parts[1:] if rel.parts and rel.parts[0] == "WisprLocal" else rel.parts
                    if not parts:
                        continue
                    dest = self.install_dir.joinpath(*parts)
                    if member.is_dir():
                        dest.mkdir(parents=True, exist_ok=True)
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(member) as src, open(dest, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                    if idx % 20 == 0 or idx == total:
                        pct = int((idx / total) * 100)
                        self.after(0, lambda p=pct: self.progress.configure(value=p))
                        self.after(0, lambda p=pct: self.status_var.set(f"Extracting files... {p}%"))

            exe_path = self.install_dir / "WisprLocal.exe"
            uninst_bat = self.install_dir / "Uninstall Wispr Local.bat"
            uninst_bat.write_text(
                "@echo off\r\n"
                "taskkill /F /IM WisprLocal.exe >nul 2>&1\r\n"
                'reg delete "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run" /v WisprLocal /f >nul 2>&1\r\n'
                'del "%USERPROFILE%\\Desktop\\Wispr Local.lnk" >nul 2>&1\r\n'
                'rmdir /S /Q "%APPDATA%\\WisprLocal" >nul 2>&1\r\n'
                'start "" /min cmd /c "timeout /t 1 >nul & rmdir /S /Q ^"%LOCALAPPDATA%\\Programs\\WisprLocal^""\r\n',
                encoding="utf-8",
            )
            self.after(0, lambda: self.status_var.set("Creating Desktop shortcut..."))
            create_desktop_shortcut(exe_path)

            self.after(0, lambda: self.status_var.set("Launching Wispr Local..."))
            subprocess.Popen([str(exe_path)], cwd=str(self.install_dir))
            self.after(500, self.destroy)
        except Exception as exc:
            self.after(0, lambda: messagebox.showerror("Install Failed", str(exc)))
            self.after(0, lambda: self.install_btn.config(state="normal"))


if __name__ == "__main__":
    SetupWindow().mainloop()
