"""Windows shortcut for channel setup, uploads, posts and pictures."""
import tkinter as tk
from tkinter import messagebox


if __name__ == "__main__":
    window = tk.Tk()
    window.withdraw()
    try:
        from setup_channel import Setup
        studio = Setup(window)
    except Exception as exc:
        messagebox.showerror("Could not open MyTube Studio", str(exc), parent=window)
        window.destroy()
    else:
        window.deiconify()
        window.mainloop()
