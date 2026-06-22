import base64

from odoo import api, fields, models, _
from odoo.exceptions import UserError


def _q2(value):
    """Round a quantity to a friendly 2-decimal float for the UI."""
    try:
        return float(("%0.2f" % float(value)))
    except (TypeError, ValueError):
        return 0.0


class ProductProduct(models.Model):
    _inherit = "product.product"

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------
    @api.model
    def scanner_find_by_barcode(self, barcode):
        """Return product info for a scanned/typed barcode.

        Always returns a dict so the front-end never has to guess.
        {found: False, barcode: <code>}  when nothing matches.
        """
        code = (barcode or "").strip()
        if not code:
            return {"found": False, "barcode": code}
        product = self.search([("barcode", "=", code)], limit=1)
        if not product:
            # Fall back to internal reference so a typed SKU also works.
            product = self.search([("default_code", "=", code)], limit=1)
        if not product:
            return {"found": False, "barcode": code}
        return product._scanner_info()

    def _scanner_info(self):
        self.ensure_one()
        # On-hand quantity split by internal location (what a warehouse cares about).
        locations = []
        try:
            groups = self.env["stock.quant"].read_group(
                domain=[
                    ("product_id", "=", self.id),
                    ("location_id.usage", "=", "internal"),
                ],
                fields=["quantity:sum"],
                groupby=["location_id"],
            )
            for g in groups:
                qty = g.get("quantity") or 0.0
                if abs(qty) < 0.0001:
                    continue
                loc = g.get("location_id")
                locations.append({
                    "location": loc[1] if loc else _("Unknown"),
                    "quantity": _q2(qty),
                })
        except Exception:
            locations = []

        return {
            "found": True,
            "id": self.id,
            "name": self.display_name,
            "default_code": self.default_code or "",
            "barcode": self.barcode or "",
            "uom": self.uom_id.name or "",
            "qty_available": _q2(self.qty_available),
            "image_url": "/web/image/product.product/%s/image_128" % self.id,
            "locations": locations,
            "currency": self.currency_id.symbol or "",
            "list_price": _q2(self.list_price),
        }

    # ------------------------------------------------------------------
    # Autocomplete helpers (people + locations)
    # ------------------------------------------------------------------
    @api.model
    def scanner_search_partners(self, query, limit=8):
        """People suggestions for the Deliver 'who took it' field."""
        query = (query or "").strip()
        domain = []
        if query:
            domain = ["|", ("name", "ilike", query), ("email", "ilike", query)]
        partners = self.env["res.partner"].search(domain, limit=limit, order="name")
        return [{
            "id": p.id,
            "name": p.name or "",
            "email": p.email or "",
        } for p in partners]

    @api.model
    def scanner_get_locations(self):
        """Internal locations the user can receive stock into."""
        locs = self.env["stock.location"].search([
            ("usage", "=", "internal"),
            ("company_id", "in", [self.env.company.id, False]),
        ], order="complete_name")
        # Suggest the warehouse main stock location as the default.
        default_id = False
        ptype = self.env["stock.picking.type"].search([
            ("code", "=", "incoming"),
            ("company_id", "in", [self.env.company.id, False]),
        ], limit=1)
        if ptype and ptype.default_location_dest_id:
            default_id = ptype.default_location_dest_id.id
        return {
            "default_id": default_id or (locs[:1].id if locs else False),
            "locations": [{"id": l.id, "name": l.complete_name or l.name} for l in locs],
        }

    @api.model
    def scanner_search_products(self, query, limit=8):
        """Lightweight search used when assigning a new barcode to a product."""
        query = (query or "").strip()
        domain = []
        if query:
            domain = ["|", ("name", "ilike", query), ("default_code", "ilike", query)]
        products = self.search(domain, limit=limit)
        return [{
            "id": p.id,
            "name": p.display_name,
            "default_code": p.default_code or "",
            "barcode": p.barcode or "",
        } for p in products]

    def scanner_assign_barcode(self, barcode):
        self.ensure_one()
        code = (barcode or "").strip()
        if not code:
            raise UserError(_("No barcode to assign."))
        existing = self.search([("barcode", "=", code), ("id", "!=", self.id)], limit=1)
        if existing:
            raise UserError(_("Barcode %s already belongs to %s.") % (code, existing.display_name))
        self.barcode = code
        return self._scanner_info()

    # ------------------------------------------------------------------
    # Stock movements
    # ------------------------------------------------------------------
    def _scanner_picking_type(self, code):
        ptype = self.env["stock.picking.type"].search([
            ("code", "=", code),
            ("company_id", "in", [self.env.company.id, False]),
        ], limit=1)
        if not ptype:
            raise UserError(_(
                "No %s operation type is configured. Please set up a warehouse first."
            ) % (_("delivery") if code == "outgoing" else _("receipt")))
        return ptype

    def _scanner_partner(self, recipient_name):
        name = (recipient_name or "").strip()
        if not name:
            return self.env["res.partner"]
        partner = self.env["res.partner"].search([("name", "=ilike", name)], limit=1)
        if not partner:
            partner = self.env["res.partner"].create({"name": name})
        return partner

    def _scanner_make_move(self, code, quantity, partner=None, note=False, dest_location_id=False):
        """Create + validate a single-line transfer and return the picking."""
        self.ensure_one()
        quantity = _q2(quantity)
        if quantity <= 0:
            raise UserError(_("Quantity must be greater than zero."))

        ptype = self._scanner_picking_type(code)
        src = ptype.default_location_src_id
        dest = ptype.default_location_dest_id
        if dest_location_id:
            chosen = self.env["stock.location"].browse(int(dest_location_id)).exists()
            if chosen:
                dest = chosen
        if not src or not dest:
            raise UserError(_("The operation type is missing its source or destination location."))

        origin = _("Barcode Scanner")
        if note:
            origin = "%s: %s" % (origin, note)
        picking_vals = {
            "picking_type_id": ptype.id,
            "location_id": src.id,
            "location_dest_id": dest.id,
            "company_id": self.env.company.id,
            "origin": origin,
        }
        if partner:
            picking_vals["partner_id"] = partner.id
        picking = self.env["stock.picking"].create(picking_vals)

        self.env["stock.move"].create({
            "name": self.display_name,
            "product_id": self.id,
            "product_uom_qty": quantity,
            "product_uom": self.uom_id.id,
            "location_id": src.id,
            "location_dest_id": dest.id,
            "picking_id": picking.id,
            "company_id": self.env.company.id,
        })

        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        result = picking.with_context(
            skip_backorder=True, skip_sms=True
        ).button_validate()

        warning = False
        if isinstance(result, dict) and result.get("res_model"):
            warning = _("The transfer %s was created but needs to be confirmed "
                        "manually in Inventory.") % picking.name
        return picking, warning

    # ------------------------------------------------------------------
    # Deliver (+ email the recipient)
    # ------------------------------------------------------------------
    def scanner_deliver(self, quantity, recipient_id=False, recipient_name=False, note=False):
        self.ensure_one()
        if quantity and self.qty_available + 0.0001 < _q2(quantity):
            raise UserError(_(
                "Only %(have)s %(uom)s of %(name)s in stock.") % {
                "have": _q2(self.qty_available),
                "uom": self.uom_id.name or "",
                "name": self.display_name,
            })
        partner = self.env["res.partner"]
        if recipient_id:
            partner = self.env["res.partner"].browse(int(recipient_id)).exists()
        if not partner and recipient_name:
            partner = self._scanner_partner(recipient_name)

        picking, warning = self._scanner_make_move(
            "outgoing", quantity, partner=partner or None, note=note)

        email_sent = False
        if partner and partner.email:
            email_sent = self._scanner_send_delivery_email(partner, _q2(quantity), picking)

        info = self._scanner_info()
        info.update({
            "ok": True,
            "action": "deliver",
            "moved": _q2(quantity),
            "recipient": partner.name if partner else "",
            "recipient_email": (partner.email if partner else "") or "",
            "email_sent": email_sent,
            "reference": picking.name,
            "warning": warning,
        })
        return info

    def _scanner_render_delivery_pdf(self, picking):
        """Render the official Delivery Slip (same as Print > Delivery Slip).

        Rendered here, inside the user's request, so wkhtmltopdf can load the
        company logo and stylesheet and the PDF comes out properly formatted.
        """
        pdf_content = None
        try:
            pdf_content, _dummy = self.env["ir.actions.report"]._render_qweb_pdf(
                "stock.action_report_delivery", res_ids=picking.ids)
        except Exception:
            try:
                report = self.env.ref("stock.action_report_delivery", raise_if_not_found=False)
                if report:
                    pdf_content, _dummy = report._render_qweb_pdf(picking.ids)
            except Exception:
                pdf_content = None
        return pdf_content

    def _scanner_send_delivery_email(self, partner, quantity, picking):
        self.ensure_one()
        try:
            company = self.env.company

            attachment_ids = []
            pdf_content = self._scanner_render_delivery_pdf(picking)
            if pdf_content:
                attachment = self.env["ir.attachment"].sudo().create({
                    "name": "Delivery Slip - %s - %s.pdf" % (partner.name or "", picking.name),
                    "type": "binary",
                    "datas": base64.b64encode(pdf_content),
                    "mimetype": "application/pdf",
                    "res_model": "stock.picking",
                    "res_id": picking.id,
                })
                attachment_ids = [attachment.id]

            body = (
                "<p>Hi %(name)s,</p>"
                "<p>This confirms that <strong>%(qty)s &#215; %(product)s</strong> "
                "was delivered to you. The delivery slip is attached.</p>"
                "<p><strong>Reference:</strong> %(ref)s<br/>"
                "<strong>Date:</strong> %(date)s</p>"
                "<p>Regards,<br/>%(company)s</p>"
            ) % {
                "name": partner.name or "",
                "qty": quantity,
                "product": self.display_name,
                "ref": picking.name,
                "date": fields.Date.to_string(fields.Date.context_today(self)),
                "company": company.name or "",
            }
            mail = self.env["mail.mail"].sudo().create({
                "subject": _("Delivery Slip - %(partner)s - %(ref)s") % {
                    "partner": partner.name or "",
                    "ref": picking.name,
                },
                "body_html": body,
                "email_to": partner.email,
                "email_from": company.email or self.env.user.email_formatted or False,
                "attachment_ids": [(6, 0, attachment_ids)],
                "auto_delete": True,
            })
            mail.send(raise_exception=False)
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Receive (into a chosen location)
    # ------------------------------------------------------------------
    def scanner_receive(self, quantity, location_id=False, note=False):
        self.ensure_one()
        dest = self.env["stock.location"]
        if location_id:
            dest = self.env["stock.location"].browse(int(location_id)).exists()
        picking, warning = self._scanner_make_move(
            "incoming", quantity, note=note,
            dest_location_id=dest.id if dest else False)
        info = self._scanner_info()
        info.update({
            "ok": True,
            "action": "receive",
            "moved": _q2(quantity),
            "location": dest.complete_name if dest else "",
            "reference": picking.name,
            "warning": warning,
        })
        return info
