{
    "name": "Camera Barcode Scanner",
    "version": "18.0.3.0.0",
    "category": "Inventory",
    "summary": "Warehouse barcode scanner: scan, view stock, deliver, and receive from a phone or laptop camera.",
    "description": """
Camera Barcode Scanner (Professional)
=====================================

A simple, touch-friendly barcode tool built for warehouse staff on Odoo
Community. Scan a product with the device camera and immediately:

* See the product, its image, on-hand quantity and stock per location.
* **Deliver** units to a person (records who took them and reduces stock).
* **Receive** units into stock.
* **Open** the full product record in one tap.
* Assign a brand-new barcode to a product that doesn't have one yet.

Manual entry is available everywhere as a fallback. The camera requires an
HTTPS (secure) connection; manual entry works over plain HTTP too.
""",
    "author": "Ramez",
    "website": "",
    "license": "LGPL-3",
    "depends": ["stock", "web", "mail"],
    "data": [
        "views/scanner_menu.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "camera_barcode_scanner/static/src/scanner_action.js",
            "camera_barcode_scanner/static/src/scanner_action.xml",
            "camera_barcode_scanner/static/src/scanner_action.scss",
        ],
    },
    "application": True,
    "installable": True,
}
