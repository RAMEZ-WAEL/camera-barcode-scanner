# Camera Barcode Scanner (Professional) — Odoo 18 Community

A touch-friendly barcode tool for warehouse staff. Scan a product with a phone
or laptop camera and act on it immediately.

## What it does (v18.0.3.0.0)

- **Scan → product** with image, reference, barcode, on-hand quantity and stock
  per location.
- **Deliver** — pick the person from a live **name autocomplete**, confirm, and
  the on-hand stock drops. A confirmation email with the **official Delivery Slip
  PDF (with your logo)** is sent to that person automatically.
- **Receive** — choose **which location** to receive into from the list of your
  internal locations; stock increases there.
- **Open product**, **Assign barcode** to an unknown scan, **Recent** activity,
  beep + vibration feedback, and the page **scrolls** on phone and laptop.

## Requirements
- Camera needs **HTTPS**. Everything else works over HTTP too.
- A warehouse must exist (Odoo creates one by default).

## Install / Upgrade
```
rm -rf /opt/odoo-server/addons/camera_barcode_scanner
unzip -o /tmp/cbs.zip -d /opt/odoo-server/addons/
/opt/odoo-server/venv/bin/python /opt/odoo-server/odoo-bin -c /etc/odoo/odoo.conf -d odoo_db -u camera_barcode_scanner --stop-after-init
systemctl start odoo
```
Then hard-refresh the browser (Ctrl+Shift+R).

## Note on the delivery email
This module now sends its own delivery email **with the correct PDF**. If you had
a separate "auto email on delivery" set up earlier (which produced a logo-less
PDF), disable it so recipients don't get two emails.
