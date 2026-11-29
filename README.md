# MikroTik VPN Panel

پنل فارسی مدیریت تونل‌ها و کاربران. نصب‌کننده برای یک VPS تازه با Ubuntu 22.04/24.04 یا Debian 12/13 طراحی شده است.

![نمای پنل با داده‌های نمونه](docs/images/dashboard-public.png)

## یک دستور روی سرور

دامنه، پورت WAN و شبکهٔ LAN خودتان را جایگزین کنید. از پوشهٔ پروژه اجرا کنید:

```bash
sudo bash install.sh --domain vpn.example.com --wan-interface ether1 --lan-subnet 192.168.88.0/24
```

نصب‌کننده SSTP، OpenVPN روی UDP و TCP، L2TP/IPsec و پنل را راه می‌اندازد. رمزهای تصادفی تولید می‌شوند و اطلاعات نهایی در `/root/codex-vpn-install-info.txt` ذخیره می‌شود. برای استفاده از رمز دلخواه، متغیرهای محیطی `PANEL_PASSWORD`، `VPN_PASSWORD` و `IPSEC_PSK` را هنگام اجرا تعیین کنید.

## یک دستور روی میکروتیک

از سرور، `/root/mikrotik-setup.rsc` و `/root/mikrotik-ca.crt` را بگیرید و در WinBox → Files بارگذاری کنید. در New Terminal اجرا کنید:

```routeros
/import file-name=mikrotik-setup.rsc
```

گام‌های تصویری، راه ورود به پنل از SSH، پورت‌ها و روش آزمایش تعویض مودم در [راهنمای فارسی](docs/FA-QUICKSTART.md) آمده‌اند.

```bash
sudo /usr/local/sbin/codex-vpn-healthcheck
```
