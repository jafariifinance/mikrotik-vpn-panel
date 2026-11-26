# آموزش فوق‌ساده نصب سرور و MikroTik

این راهنما طوری نوشته شده که بیشتر کارها فقط با Copy/Paste انجام شود. هیچ‌کدام از رمزهای واقعی داخل GitHub ذخیره نمی‌شوند؛ رمزهایی که خودتان در دستور می‌نویسید فقط روی سرور شما ذخیره می‌شوند.

## آخر کار چه چیزی داریم؟

- پنل فارسی روی `http://YOUR_DOMAIN:1111`
- OpenVPN اصلی برای MikroTik
- L2TP/IPsec پشتیبان
- تعویض خودکار تونل در صورت قطع‌شدن یکی از آن‌ها
- Kill‑Switch؛ کاربران بدون VPN مستقیماً وارد اینترنت نمی‌شوند
- ساخت کاربر، فایل کانفیگ و QR از داخل پنل
- مشاهده دستگاه‌های متصل به MikroTik

![نمای پنل بعد از نصب با داده‌های نمونه و ناشناس](images/dashboard-public.png)

## مرحله 1 — چیزهایی که لازم است

فقط این موارد را آماده کنید:

1. یک VPS با Ubuntu 22.04/24.04 یا Debian 12 و دسترسی `root`.
2. یک دامنه یا زیردامنه؛ مثلاً `vpn.example.com`.
3. یک MikroTik که اینترنتش روی `ether2` و شبکه داخلی‌اش `10.77.0.0/24` باشد.
4. WinBox برای بازکردن Terminal میکروتیک.

اگر پورت یا شبکه شما فرق دارد، در دستور مرحله 3 همان مقدار خودتان را بنویسید.

## مرحله 2 — دامنه را به سرور وصل کنید

در پنل دامنه یک رکورد بسازید:

```text
Type: A
Name: vpn
Value: IP_PUBLIC_SERVER
Proxy/CDN: خاموش یا DNS only
```

بعد روی کامپیوتر تست کنید:

```bash
nslookup vpn.example.com
```

باید IP سرور را نشان دهد. اگر نشان نداد، چند دقیقه صبر کنید و دوباره تست بگیرید.

## مرحله 3 — نصب کامل سرور با یک دستور

با SSH وارد سرور شوید. فقط این مقادیر را در دستور عوض کنید: دامنه، کاربر و رمز پنل، کاربر و رمز VPN، رمز IPsec و رمز MikroTik.

```bash
curl -fsSL https://raw.githubusercontent.com/jafariifinance/mikrotik-vpn-panel/main/install.sh | sudo PANEL_USER='admin' PANEL_PASSWORD='12345678' VPN_USER='mikrotik' VPN_PASSWORD='12345678' IPSEC_PSK='12345678' bash -s -- --domain vpn.example.com --panel-port 1111 --router-host 10.77.0.1 --router-user admin --router-password 'MIKROTIK_PASSWORD' --wan-interface ether2 --lan-subnet 10.77.0.0/24
```

طبیعی است نصب چند دقیقه طول بکشد. وقتی تمام شود، پایین ترمینال اطلاعات ورود را می‌بینید. اگر بعداً اطلاعات را گم کردید:

```bash
sudo cat /root/codex-vpn-install-info.txt
```

## مرحله 4 — بازکردن پورت‌ها

در فایروال شرکت VPS یا پنل دیتاسنتر این پورت‌ها را Allow کنید:

```text
TCP: 1111, 11941
UDP: 11942, 500, 4500, 1701
```

پورت SSH خودتان، معمولاً `22` یا `4466`، باید باز بماند. اگر UFW روی خود سرور فعال است:

```bash
sudo ufw allow 1111/tcp && sudo ufw allow 11941/tcp && sudo ufw allow 11942/udp && sudo ufw allow 500/udp && sudo ufw allow 4500/udp && sudo ufw allow 1701/udp && sudo ufw reload
```

## مرحله 5 — تنظیم MikroTik فقط با Paste

روی سرور بزنید:

```bash
sudo cat /root/mikrotik-setup.rsc
```

1. کل خروجی را Copy کنید.
2. WinBox را باز کنید و به MikroTik وصل شوید.
3. روی `New Terminal` بزنید.
4. متن را Paste کنید و Enter بزنید.
5. صبر کنید تا پیام `DONE` ظاهر شود.

اسکریپت فقط مواردی را که نام یا Comment آن‌ها `codex-` است جایگزین می‌کند و تنظیمات دیگر روتر را پاک نمی‌کند.

## مرحله 6 — بررسی اتصال MikroTik

این دستورها را در Terminal میکروتیک اجرا کنید:

```routeros
/interface ovpn-client print detail where name="ovpn-codex"
/interface l2tp-client print detail where name="l2tp-codex"
/ip route print where comment~"codex-vpn"
```

در تونل‌ها باید `running=yes` و در مسیر OpenVPN باید `active=yes` دیده شود. تست IP خروجی از دستگاه متصل به MikroTik:

```bash
curl https://api.ipify.org
```

باید IP سرور VPN نمایش داده شود، نه IP اینترنت خانه.

## مرحله 7 — ورود به پنل

در مرورگر باز کنید:

```text
http://vpn.example.com:1111
```

نام کاربری و رمز همان `PANEL_USER` و `PANEL_PASSWORD` مرحله 3 است.

![صفحه واقعی مدیریت کاربران با داده‌های نمونه و ناشناس](images/users-public.png)

## مرحله 8 — ساخت کاربر جدید

1. وارد تب `کاربران` شوید.
2. پروتکل را انتخاب کنید.
3. نام و رمز را بنویسید.
4. روی `ساخت کاربر` بزنید.
5. روی کاربر و بعد `جزئیات` بزنید.
6. برای OpenVPN فایل کانفیگ یا QR را بگیرید.

## مرحله 9 — تست سلامت با یک دستور

```bash
sudo /usr/local/sbin/codex-vpn-healthcheck
```

باید همه سطرها `[OK]` باشند. وضعیت کامل سرویس‌ها:

```bash
sudo systemctl --no-pager --full status vpn-panel openvpn-server@codex6 openvpn-server@codexudp strongswan-starter xl2tpd
```

## اگر چیزی خراب شد

نصب‌کننده را با همان مقادیر مرحله 3 دوباره اجرا کنید. بعد:

```bash
sudo /usr/local/sbin/codex-vpn-healthcheck
sudo journalctl -u vpn-panel -n 50 --no-pager
sudo journalctl -u openvpn-server@codex6 -n 50 --no-pager
sudo journalctl -u strongswan-starter -n 50 --no-pager
getent hosts vpn.example.com
sudo ss -lntup | grep -E '1111|11941|11942|:500 |:4500 |:1701 '
```

## نکته سرعت

روترهای ضعیف مثل hAP lite هنگام OpenVPN ممکن است CPU را به 100٪ برسانند. برای سرعت بالاتر از MikroTik قوی‌تر با حداقل 64MB RAM و RouterOS 7/WireGuard استفاده کنید.

## کنترل حجم لاگ

Timer هر 30 دقیقه حجم لاگ‌ها را بررسی می‌کند و در صورت عبور مجموع آن‌ها از 500MB پاک‌سازی انجام می‌دهد:

```bash
systemctl status codex-log-guard.timer --no-pager
```


