# MikroTik VPN Panel

پنل فارسی مدیریت MikroTik و نصب خودکار OpenVPN، L2TP/IPsec، Failover و Kill‑Switch روی Ubuntu/Debian.

![نمای داشبورد با داده‌های نمونه و ناشناس](docs/images/dashboard-public.png)

## نصب خیلی سریع

فقط مقادیر داخل کادر زیر را عوض کنید و کل دستور را در ترمینال سرور Paste کنید:

```bash
curl -fsSL https://raw.githubusercontent.com/jafariifinance/mikrotik-vpn-panel/main/install.sh | sudo PANEL_USER='admin' PANEL_PASSWORD='12345678' VPN_USER='mikrotik' VPN_PASSWORD='12345678' IPSEC_PSK='12345678' bash -s -- --domain vpn.example.com --router-host 10.77.0.1 --router-user admin --router-password 'MIKROTIK_PASSWORD' --wan-interface ether2 --lan-subnet 10.77.0.0/24
```

نصب‌کننده در پایان تمام اطلاعات ورود را چاپ می‌کند و دو فایل مهم می‌سازد:

```text
/root/codex-vpn-install-info.txt   اطلاعات نهایی ورود
/root/mikrotik-setup.rsc           تنظیم آماده Paste برای MikroTik
```

بعد در سرور اجرا کنید:

```bash
cat /root/mikrotik-setup.rsc
```

تمام خروجی را کپی کنید، داخل `WinBox → New Terminal` بچسبانید و Enter بزنید.

## آموزش تصویری و قدم‌به‌قدم

راهنمای کامل فارسی در [docs/FA-QUICKSTART.md](docs/FA-QUICKSTART.md) است.

## امکانات

- پنل فارسی روی پورت `1111`
- OpenVPN UDP روی `11942` برای کاربران نرم‌افزاری
- OpenVPN TCP روی `11941` برای RouterOS 6
- L2TP/IPsec روی UDP `500`، `4500` و `1701`
- مسیر اصلی و پشتیبان خودکار روی MikroTik
- Kill‑Switch برای جلوگیری از خروج مستقیم اینترنت
- استفاده از دامنه؛ تغییر IP سرور بدون تغییر دستی MikroTik
- ساخت، غیرفعال‌سازی و حذف کاربر از پنل
- فایل OpenVPN و QR برای اتصال سریع
- نمایش تونل‌ها، دستگاه‌ها، DHCP، ARP، مصرف و وضعیت سرویس‌ها
- نگهداری مجموع لاگ‌ها زیر `500MB`
- نصب تکرارپذیر؛ اجرای دوباره نصب‌کننده تنظیمات پروژه را تعمیر می‌کند

## بررسی سلامت

```bash
sudo /usr/local/sbin/codex-vpn-healthcheck
```

مشاهده دوباره اطلاعات نصب:

```bash
sudo cat /root/codex-vpn-install-info.txt
```

## پارامترها

```text
--domain NAME          دامنه عمومی سرور؛ اجباری
--panel-port PORT      پورت پنل؛ پیش‌فرض 1111
--router-host IP       IP داخلی MikroTik؛ پیش‌فرض 10.77.0.1
--router-user USER     کاربر API میکروتیک؛ پیش‌فرض admin
--router-password PASS رمز API میکروتیک
--wan-interface NAME   پورت اینترنت میکروتیک؛ پیش‌فرض ether2
--lan-subnet CIDR      شبکه کاربران؛ پیش‌فرض 10.77.0.0/24
```

رمزها محدودیت پیچیدگی ندارند و فقط نباید خالی یا دارای خط جدید باشند. برای سرور اینترنتی، رمز ساده خطر امنیتی دارد.

## سازگاری و سرعت

این پروژه با RouterOS 6.49 و Ubuntu آزمایش شده است. روی روترهای ضعیف مثل hAP lite، سرعت OpenVPN به توان CPU روتر محدود می‌شود؛ برای سرعت بالاتر از سخت‌افزار قوی‌تر و RouterOS 7/WireGuard استفاده کنید.


