"""Local three-frame review. The original images are opened read-only."""
import argparse
import csv
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageOps, ImageTk

from prepare import LABELS, Path, inventory, write


def preview(path, size):
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail(size, Image.Resampling.LANCZOS)
        return image.copy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--images", required=True, type=Path)
    args = parser.parse_args()
    path = args.run / "labels.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        fields = next(reader)
        rows = list(reader)
    candidates, _ = inventory(args.images)
    if (fields != LABELS or not rows or any(len(r) != 6 for r in rows)
            or sorted((r[0], r[3:]) for r in rows) != [(r[0], r[3:]) for r in candidates]):
        parser.error("画像と labels.csv の組が一致しないか、対象がありません")

    root = tk.Tk()
    root.title("木曽町  |  撮影サイクルの確認")
    width, height = root.winfo_screenwidth(), root.winfo_screenheight()
    header = ttk.Label(root, padding=12, font=("", 12))
    header.pack()
    strip = tk.Frame(root, bg="#18222b")
    strip.pack(fill="both", expand=True)
    panels = [tk.Label(strip, bg="#18222b", fg="white") for _ in range(3)]
    for panel in panels:
        panel.pack(side="left", expand=True, padx=2, pady=8)
    ttk.Label(root, text="画像をクリックで拡大    ｜    1枚でも野生動物がいれば「あり」。人・車両のみは「なし」。", padding=8).pack()
    bar = ttk.Frame(root, padding=8)
    bar.pack()
    buttons = []
    options = [("day", "1", "昼 あり"), ("day", "0", "昼 なし"),
               ("night", "1", "夜 あり"), ("night", "0", "夜 なし")]
    names = {(p, y): title for p, y, title in options}
    pending = {i for i, r in enumerate(rows) if tuple(r[1:3]) not in names}
    index = min(pending, default=0)
    stamp = path.stat().st_mtime_ns

    def enlarge(file):
        win = tk.Toplevel(root)
        win.title(file.name)
        photo = ImageTk.PhotoImage(preview(file, (int(width*.9), int(height*.8))))
        label = tk.Label(win, image=photo)
        label.image = photo
        label.pack()
        win.bind("<Escape>", lambda event: win.destroy())

    def show(i):
        nonlocal index
        index = i % len(rows)
        row = rows[index]
        current = names.get(tuple(row[1:3]), "未入力")
        header.config(text=f"{index+1} / {len(rows)}    残り {len(pending)}組    {row[0]}    {current}")
        ok = True
        for panel, name in zip(panels, row[3:]):
            file = args.images / name
            panel.unbind("<Button-1>")
            try:
                panel.image = ImageTk.PhotoImage(preview(file, (int(width*.30), int(height*.55))))
                panel.config(image=panel.image, cursor="hand2")
                panel.bind("<Button-1>", lambda event, p=file: enlarge(p))
            except (OSError, ValueError):
                panel.config(image="", text=f"読込エラー {file.name}", cursor="")
                ok = False
        for button in buttons:
            button.config(state="normal" if ok else "disabled")

    def save(period, animal):
        nonlocal stamp
        new = rows[index].copy()
        new[1:3] = [period, animal]
        temp = path.with_suffix(".tmp")
        try:
            if path.stat().st_mtime_ns != stamp:
                raise OSError("別の画面で変更されています。開き直してください")
            write(temp, LABELS, (new if j == index else r for j, r in enumerate(rows)))
            temp.replace(path)
            stamp = path.stat().st_mtime_ns
        except OSError as error:
            messagebox.showerror("保存失敗", str(error))
            return
        rows[index] = new
        pending.discard(index)
        if pending:
            show(min(pending, key=lambda j: (j-index) % len(rows)))
        else:
            show(index)
            messagebox.showinfo("保存済み", "全組入力済みです。check で集計を確認してください。")

    ttk.Button(bar, text="← 前へ", command=lambda: show(index-1)).pack(side="left")
    for p, y, title in options:
        b = ttk.Button(bar, text=title, command=lambda a=p, v=y: save(a, v))
        b.pack(side="left", padx=4)
        buttons.append(b)
    ttk.Button(bar, text="次へ →", command=lambda: show(index+1)).pack(side="left")
    show(index)
    root.mainloop()


if __name__ == "__main__":
    main()
