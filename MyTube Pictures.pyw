"""Double-click to edit the channel banner, profile photo and page backgrounds."""
from tkinter import messagebox


def main():
    try:
        from channel_art import PictureEditor
        editor = PictureEditor()
        editor.root.mainloop()
    except ModuleNotFoundError as exc:
        if exc.name == "PIL":
            messagebox.showerror("MyTube Pictures", "Install the picture tools with python -m pip install Pillow, then reopen MyTube Pictures.")
        else:
            messagebox.showerror("MyTube Pictures", str(exc))
    except (ValueError, OSError) as exc:
        messagebox.showerror("MyTube Pictures", str(exc))


if __name__ == "__main__":
    main()
