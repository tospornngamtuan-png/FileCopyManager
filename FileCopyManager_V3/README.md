# File Copy Manager V3

รุ่นปรับหน้าตาให้สวยขึ้น และเพิ่ม `bg.jpeg` เป็น Logo ในส่วน Header

## จุดเด่น
- Logo `bg.jpeg` ถูกปรับขนาดอัตโนมัติเป็น 72x72 และครอปให้พอดี
- ใช้ Pillow เพื่อรองรับ JPEG
- `ICON.ico` ยังใช้เป็นไอคอนของ EXE ได้ ถ้าวางไว้ในโฟลเดอร์เดียวกับ `main.py`
- Copy แบบตรวจสอบรายไฟล์ ไม่ข้ามทั้งโฟลเดอร์เพียงเพราะชื่อโฟลเดอร์ซ้ำ
- Preview รายการไฟล์
- Skip / Overwrite
- ตรวจ SHA-256
- ตรวจพื้นที่ปลายทาง
- Profile
- Scheduler
- Pause / Resume / Stop
- Log และ Progress

## ทดสอบด้วย Python

```powershell
python -m pip install -r requirements.txt
python main.py
```

## สร้าง EXE

วาง `ICON.ico` ไว้ข้าง `main.py` (ถ้ามี) แล้วดับเบิลคลิก:

`build_exe.bat`

โปรแกรมจะฝัง `bg.jpeg` เข้าไปใน EXE ด้วย จึงไม่จำเป็นต้องวาง `bg.jpeg` ไว้ข้าง EXE ตอนใช้งาน
