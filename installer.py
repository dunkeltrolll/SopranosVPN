"""
SopranosVPN — Instalador / Desinstalador Windows
Instala SopranosVPN.exe em C:\\Program Files\\SopranosVPN, cria atalhos,
opcionalmente configura inicializacao em segundo plano na bandeja (System Tray)
e registra o desinstalador em "Aplicativos instalados" do Windows.
"""

import ctypes
import os
import shutil
import subprocess
import sys
import winreg
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

APP_NAME = "SopranosVPN"
APP_VERSION = "1.0.0"
INSTALL_DIR = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / APP_NAME
TARGET_EXE = INSTALL_DIR / "SopranosVPN.exe"
UNINSTALL_EXE = INSTALL_DIR / "Uninstall.exe"
UNINSTALL_REG = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\SopranosVPN"
TASK_NAME = "SopranosVPN"
FW_RULE = "SopranosVPN-KillSwitch"
NOWIN = 0x08000000

BG = "#140D1C"
CARD = "#1A1224"
TEXT = "#FFFFFF"
MUTED = "#D8B4FE"
BORDER = "#9D35F5"
ACCENT = "#9D05FC"
ACCENT_H = "#B43BFF"
FONT = "Segoe UI"


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate():
    if getattr(sys, "frozen", False):
        params = " ".join(f'"{a}"' for a in sys.argv[1:])
    else:
        params = " ".join(f'"{a}"' for a in sys.argv)
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
    sys.exit(0)


def _res_dir():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _create_shortcut(lnk_path: Path, target: Path, icon: Path, args: str = ""):
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    ps = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
        f"'{str(lnk_path)}'); "
        f"$s.TargetPath = '{str(target)}'; "
        f"$s.Arguments = '{args}'; "
        f"$s.WorkingDirectory = '{str(target.parent)}'; "
        f"$s.IconLocation = '{str(icon)},0'; "
        "$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        creationflags=NOWIN,
        check=True,
    )


def _desktop_lnk():
    pub = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop" / f"{APP_NAME}.lnk"
    usr = Path.home() / "Desktop" / f"{APP_NAME}.lnk"
    return usr if usr.parent.exists() else pub


def _startmenu_lnk():
    progdata = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
    return progdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_NAME / f"{APP_NAME}.lnk"


def _set_autostart(enabled: bool):
    subprocess.run(
        ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
        capture_output=True,
        creationflags=NOWIN,
    )
    if enabled:
        subprocess.run(
            [
                "schtasks",
                "/Create",
                "/TN",
                TASK_NAME,
                "/TR",
                f'"{TARGET_EXE}" --minimized',
                "/SC",
                "ONLOGON",
                "/RL",
                "HIGHEST",
                "/F",
            ],
            capture_output=True,
            creationflags=NOWIN,
            check=True,
        )


def _register_uninstall():
    with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, UNINSTALL_REG) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, str(INSTALL_DIR))
        winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, str(TARGET_EXE))
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ, f'"{UNINSTALL_EXE}" --uninstall')
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


def _unregister_uninstall():
    try:
        winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, UNINSTALL_REG)
    except FileNotFoundError:
        pass


def do_uninstall():
    if not messagebox.askyesno(
        f"Desinstalar {APP_NAME}",
        f"Deseja desinstalar o {APP_NAME} do computador?\n\n"
        "(Suas configurações e .conf em %APPDATA%\\SopranosVPN serão mantidos.)",
    ):
        return

    for proc_name in ("SopranosVPN.exe", "sing-box.exe"):
        subprocess.run(["taskkill", "/F", "/IM", proc_name], capture_output=True, creationflags=NOWIN)
    subprocess.run(
        ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FW_RULE}"],
        capture_output=True,
        creationflags=NOWIN,
    )
    _set_autostart(False)
    _unregister_uninstall()

    for lnk in (_desktop_lnk(), _startmenu_lnk()):
        try:
            lnk.unlink()
        except Exception:
            pass
    try:
        _startmenu_lnk().parent.rmdir()
    except Exception:
        pass

    messagebox.showinfo(APP_NAME, f"{APP_NAME} foi desinstalado com sucesso.")
    # Remove a pasta de instalacao apos fechar este processo
    subprocess.Popen(
        ["cmd", "/c", f'timeout /t 2 /nobreak >nul & rmdir /s /q "{INSTALL_DIR}"'],
        creationflags=NOWIN,
    )
    sys.exit(0)


class InstallerApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title(f"Instalador — {APP_NAME}")
        self.geometry("440x380")
        self.resizable(False, False)
        self.configure(fg_color=BG)

        ico = _res_dir() / "sopranos_icon.ico"
        if ico.exists():
            self.iconbitmap(str(ico))

        card = ctk.CTkFrame(self, fg_color=CARD, corner_radius=16, border_width=1, border_color=BORDER)
        card.pack(fill="both", expand=True, padx=22, pady=22)

        ctk.CTkLabel(
            card, text=f"Instalar {APP_NAME}", font=(FONT, 22, "bold"), text_color=TEXT
        ).pack(anchor="w", padx=20, pady=(20, 4))
        ctk.CTkLabel(
            card,
            text=f"Destino: {INSTALL_DIR}",
            font=(FONT, 11),
            text_color=MUTED,
        ).pack(anchor="w", padx=20, pady=(0, 16))

        self.var_desktop = ctk.BooleanVar(value=True)
        self.var_startmenu = ctk.BooleanVar(value=True)
        self.var_autostart = ctk.BooleanVar(value=True)
        self.var_launch = ctk.BooleanVar(value=True)

        for text, var in (
            ("Criar atalho na Área de Trabalho", self.var_desktop),
            ("Criar atalho no Menu Iniciar", self.var_startmenu),
            ("Iniciar com o Windows (em segundo plano na bandeja)", self.var_autostart),
            ("Abrir o SopranosVPN ao concluir", self.var_launch),
        ):
            ctk.CTkCheckBox(
                card,
                text=text,
                variable=var,
                fg_color=ACCENT,
                hover_color=ACCENT_H,
                text_color=TEXT,
                font=(FONT, 13),
            ).pack(anchor="w", padx=20, pady=6)

        self.status_lbl = ctk.CTkLabel(card, text="", font=(FONT, 11), text_color=MUTED)
        self.status_lbl.pack(anchor="w", padx=20, pady=(8, 4))

        self.btn_install = ctk.CTkButton(
            card,
            text="Instalar",
            height=44,
            corner_radius=12,
            fg_color=ACCENT,
            hover_color=ACCENT_H,
            text_color=TEXT,
            font=(FONT, 15, "bold"),
            command=self.install,
        )
        self.btn_install.pack(fill="x", padx=20, pady=(8, 18))

    def install(self):
        self.btn_install.configure(state="disabled")
        self.status_lbl.configure(text="Instalando...")
        self.update_idletasks()
        try:
            src_exe = _res_dir() / "SopranosVPN.exe"
            if not src_exe.exists():
                src_exe = Path(__file__).resolve().parent / "dist" / "SopranosVPN.exe"
            if not src_exe.exists():
                raise FileNotFoundError("SopranosVPN.exe embutido não encontrado.")

            # Encerra instancia anterior se estiver aberta
            subprocess.run(["taskkill", "/F", "/IM", "SopranosVPN.exe"], capture_output=True, creationflags=NOWIN)
            INSTALL_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_exe, TARGET_EXE)

            if getattr(sys, "frozen", False):
                shutil.copy2(sys.executable, UNINSTALL_EXE)

            if self.var_desktop.get():
                _create_shortcut(_desktop_lnk(), TARGET_EXE, TARGET_EXE)
            if self.var_startmenu.get():
                _create_shortcut(_startmenu_lnk(), TARGET_EXE, TARGET_EXE)
            _set_autostart(bool(self.var_autostart.get()))
            _register_uninstall()

            self.status_lbl.configure(text="Instalação concluída!")
            messagebox.showinfo(
                APP_NAME,
                f"{APP_NAME} instalado com sucesso em:\n{INSTALL_DIR}\n\n"
                "Ao fechar a janela (X), ele continua rodando na bandeja do sistema "
                "(perto do relógio). Para encerrar de vez, clique com o botão direito "
                "no ícone da bandeja e escolha 'Sair de SopranosVPN'.",
            )
            if self.var_launch.get():
                subprocess.Popen([str(TARGET_EXE)], cwd=str(INSTALL_DIR))
            self.destroy()
        except Exception as e:
            self.btn_install.configure(state="normal")
            self.status_lbl.configure(text="Erro na instalação.")
            messagebox.showerror(APP_NAME, f"Erro ao instalar: {e}")


def main():
    if os.name != "nt":
        print("Este instalador é só para Windows.")
        return
    if not is_admin():
        elevate()
    if "--uninstall" in sys.argv[1:]:
        do_uninstall()
        return
    InstallerApp().mainloop()


if __name__ == "__main__":
    main()
