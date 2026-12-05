from __future__ import annotations

import copy
import html
import sqlite3
from collections import defaultdict
from string import Template
import os, sys
import tempfile

from PySide6.QtCore import QDate, Qt, QSize, QRectF
from PySide6.QtGui import (
    QColor,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
    QTextDocument,
    QPen
)
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QComboBox,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import QPixmap

if __package__:
    from .database import InvoiceDatabase
    from .models import Invoice, InvoiceLine, Vendor
else:
    from database import InvoiceDatabase
    from models import Invoice, InvoiceLine, Vendor

from main_definitions import *
from database_v1 import Database as InventoryDatabase
from pages import DashboardPage, ProductPage



# ---------------------------------------------------------------------------
# Paleta extraída de la imagen de referencia (valores medidos píxel a píxel)
# ---------------------------------------------------------------------------
COLOR_BACKGROUND = "#ffffff"   # fondo general
COLOR_LABEL = "#6b7280"        # etiquetas ("Invoice Date", "Payment terms", ...)
COLOR_VALUE = "#017e84"        # texto de los valores (teal)
COLOR_UNDERLINE = "#ced4da"    # línea inferior en reposo
COLOR_UNDERLINE_FOCUS = "#017e84"  # línea inferior con foco (campo activo)
COLOR_ARROW = "#60aeb2"        # flecha del desplegable
COLOR_PANEL = "#f9fafb"        # gris muy claro (barra superior de la referencia)
COLOR_PANEL_BORDER = "#d8dadd" # borde de esa barra
COLOR_SELECTION = "#d9eced"    # selección / hover (derivado del teal, no está en la imagen)

FONT_FAMILY = '"Segoe UI", "Open Sans", "Helvetica Neue", Arial, sans-serif'
FONT_SIZE_PX = 13

FIELD_HEIGHT = 34              # separación entre líneas en la referencia: 34 px
LABEL_WIDTH = 100

def make_arrow_icon() -> str:
    """Genera la flechita (8x4 px, escalonada como en la referencia) y devuelve su ruta."""
    pm = QPixmap(8, 4)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(COLOR_ARROW))
    # filas de 8, 6, 4 y 2 px de ancho, igual que en la imagen
    for row, (x, w) in enumerate([(0, 8), (1, 6), (2, 4), (3, 2)]):
        p.drawRect(x, row, w, 1)
    p.end()

    path = os.path.join(tempfile.gettempdir(), "invoice_form_arrow.png")
    pm.save(path, "PNG")
    return path.replace("\\", "/")



class InvoiceStatusIndicator(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._status = "Draft"
        self.setFixedSize(142, 30)
        self.setAccessibleName("Invoice status")

    def set_status(self, status: str) -> None:
        self._status = status
        self.setAccessibleDescription(status)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = float(self.width()) - 1
        height = float(self.height()) - 1
        tip = 10.0
        gap = 10.0
        split = int(self.width()/2-gap) ## else 53
        midpoint = height / 2
        active = QColor("#62b9b3") ## "#62b9b3" if def else "#017E84"
        inactive_border = QColor("#dfe3e8")
        inactive_fill = QColor("#e9ebee")
        active_fill = QColor("#749eff")

        draft_path = QPainterPath()
        draft_path.moveTo(0.5, 0.5)
        draft_path.lineTo(split, 0.5)
        draft_path.lineTo(split + tip, midpoint)
        draft_path.lineTo(split, height + 0.5)
        draft_path.lineTo(0.5, height + 0.5)
        draft_path.closeSubpath()

        current_path = QPainterPath()
        current_path.moveTo(split + gap, 0.5)
        current_path.lineTo(width, 0.5)
        current_path.lineTo(width, height + 0.5)
        current_path.lineTo(split + gap, height + 0.5)
        current_path.lineTo(split + tip + gap, midpoint)
        current_path.closeSubpath()

        draft_active = self._status == "Draft"
        #p = QPen("#3e41ff")
        #p.setWidth(2)
        painter.setPen(QPen("#3e41ff"))
        painter.setBrush(active_fill if draft_active else inactive_fill)
        painter.drawPath(draft_path)
        painter.setBrush(inactive_fill if draft_active else active_fill)
        painter.drawPath(current_path)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(active if draft_active else inactive_border, 1))
        painter.drawPath(draft_path)
        painter.setPen(QPen(inactive_border if draft_active else active, 1))
        painter.drawPath(current_path)

        painter.setPen(QColor("#333943" if draft_active else "#68707b"))
        painter.drawText(
            QRectF(2, 0, split - 6, height),
            Qt.AlignmentFlag.AlignCenter,
            "Draft",
        )
        current_status = self._status if self._status != "Draft" else "Posted"
        painter.setPen(QColor("#68707b" if draft_active else "#333943"))
        painter.drawText(
            QRectF(
                split + tip + gap,
                0,
                width - split - tip - gap,
                height,
            ),
            Qt.AlignmentFlag.AlignCenter,
            current_status,
        )


class MainWindow(QMainWindow):
    def __init__(self, database: InvoiceDatabase) -> None:
        super().__init__()
        self.database = database
        self.current_invoice = Invoice()
        self._loading = False
        self._dirty = False
        self._page_names = [
            "Inicio",
            "Productos",
            "Facturación",
            "Dashboard",
            "Clientes",
            "Proveedor",
            "Reportes",
            "Configuracion",
        ]
        self.inventory_database = InventoryDatabase()
        self.setWindowTitle("App Facturación")
        self.resize(1240, 850)
        self.setMinimumSize(980, 680)
        self.setStyleSheet(self._style_sheet().substitute(
                                background=COLOR_BACKGROUND,
                                font_family=FONT_FAMILY,
                                font_size=FONT_SIZE_PX,
                                label=COLOR_LABEL,
                                value=COLOR_VALUE,
                                underline=COLOR_UNDERLINE,
                                underline_focus=COLOR_UNDERLINE_FOCUS,
                                selection=COLOR_SELECTION,
                                panel=COLOR_PANEL,
                                panel_border=COLOR_PANEL_BORDER,
                                arrow=make_arrow_icon(),
                                )
        )
        self._build_ui()
        self._refresh_pages()
        invoices = self.database.list_invoices()
        if invoices:
            self._show_invoice(invoices[0])
        else:
            self._new_invoice()

    @staticmethod
    def _style_sheet() -> Template:
        return Template("""
            QWidget {
                color: #242a35;
                font-family: "Segoe UI", Arial, sans-serif;
                font-size: 13px;
            }
            QMainWindow, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {
                background: #f7f8fa;
            }
            QFrame#topBar {
                background: #ffffff;
                border-bottom: 1px solid #dfe3e8;
            }
            QFrame#invoiceCard, QFrame#pageCard {
                background: #ffffff;
                border: 1px solid #dfe3e8;
                border-radius: 5px;
            }
            QFrame#actionBar {
                background: #ffffff;
                border: 1px solid #e1e4e8;
                border-radius: 4px;
            }
            QLabel#appMark {
                color: #ffffff;
                background: #168bd2;
                border-radius: 4px;
                font-weight: 700;
                padding: 5px 8px;
            }
            QLabel#appName {
                color: #252b35;
                font-size: 16px;
                font-weight: 600;
            }
            QPushButton {
                background: #f0f2f5;
                border: 1px solid #e1e4e8;
                border-radius: 4px;
                padding: 7px 12px;
            }
            QPushButton:hover { background: #e7eaee; }
            QPushButton:disabled { color: #a7adb7; background: #f4f5f7; }


            QPushButton#actionSaveButton {
                border: 1px solid #dfe3e8;
                border-radius: 4px;
                padding: 3px 10px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton#actionSaveButton:hover { 
                background: #b6f2bf;
                border-radius: 2px;
                border-color: #4ff27d; 
            }

            QPushButton#actionButton {
                color: #343943;
                background: #e9ebee;
                border: 1px solid #dfe3e8;
                border-radius: 4px;
                padding: 3px 10px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton#actionButton:hover { background: #dfe2e6; }
            QPushButton#actionButton:disabled {
                color: #a7adb7;
                background: #f4f5f7;
                border-color: #e8eaed;
            }
            QPushButton#primaryButton {
                color: #ffffff;
                background: #714b67;
                border-color: #714b67;
                font-weight: 600;
                padding: 3px 10px;
                font-size: 12px;
            }
            QPushButton#primaryButton:hover { background: #5e3d55; }
            QPushButton#primaryButton:disabled {
                color: #e5dfe3;
                background: #a58c9d;
                border-color: #a58c9d;
            }

            QPushButton#anotherprimaryButton:enabled {
                color: #ffffff;
                background: #714b67;
                border-color: #714b67;
                padding: 3px 10px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton#anotherprimaryButton:hover { background: #5e3d55; }
            QPushButton#anotherprimaryButton:disabled {
                color: #343943;
                background: #e9ebee;
                border: 1px solid #dfe3e8;
                border-radius: 4px;
                
                padding: 3px 10px;
                font-size: 12px;
                font-weight: 500;
            }

            QPushButton#navButton {
                background: transparent;
                border: none;
                padding: 9px 10px;
                min-width: 70px
            }
            QPushButton#navButton:checked {
                color: #714b67;
                border-bottom: 2px solid #714b67;
                font-weight: 600;
            }
            QPushButton#linkButton {
                color: #087c86;
                background: transparent;
                border: none;
                padding: 3px 0;
                text-align: left;
            }

/* ---------- QDateEdit ---------- */
            QDateEdit#WEstilizados, QComboBox#WEstilizados {
                background: #ffffff;
                border: none;
                border-bottom: 1px solid #cfd4dc;  /* #36a28e #1d574d #212529 */
                padding: 3px;
                selection-background-color: #cfd4dc; /* Modificar aqui. #168a75 #1d574d #017E84 */
                selection-color: #212529;
            }

            QDateEdit#WEstilizados:focus, QComboBox#WEstilizados:focus {
                border-bottom: 1px solid #36a28e;
            }

            QDateEdit#WEstilizados::drop-down, QComboBox#WEstilizados::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: center right;
                width: 20px;
                border: none;
                background: transparent;
            }

            QDateEdit#WEstilizados::down-arrow, QComboBox#WEstilizados::down-arrow {
                image: url($arrow);
                width: 8px;
                height: 4px;
            }
/* QDateEdit:end */

/* ---------- Calendario del QDateEdit ---------- */
            QCalendarWidget QWidget {
                background: $background;
                color: $label;
            }
            QCalendarWidget QWidget#qt_calendar_navigationbar {
                background: $panel;
                border-bottom: 1px solid $panel_border;
            }
            QCalendarWidget QToolButton {
                color: $value;
                background: transparent;
                border: none;
                padding: 4px 8px;
            }
            QCalendarWidget QToolButton:hover {
                background: $selection;
            }
            QCalendarWidget QAbstractItemView:enabled {
                color: $label;
                selection-background-color: $value;
                selection-color: #ffffff;
                outline: none;
            }
            QCalendarWidget QAbstractItemView:disabled {
                color: $underline;
            }
/* QCalendarWidget:end */

            QLineEdit, QComboBox, QTextEdit, QDoubleSpinBox {
                background: #ffffff;
                border: 1px solid #cfd4dc;
                border-radius: 3px;
                padding: 3px;
                selection-background-color: #714b67; /* Modificar aqui */
            }
            QLineEdit:read-only, QTextEdit:read-only, QDoubleSpinBox:disabled {
                color: #59616c;
                background: #fafbfc;
            }
            QTableWidget {
                background: #ffffff;
                border: 1px solid #e1e4e8;
                gridline-color: #e7e9ed;
                selection-background-color: #f0eaf0;
            }
            QHeaderView::section {
                background: #fbfbfc;
                border: none;
                border-bottom: 1px solid #e1e4e8;
                color: #39414d;
                font-weight: 600;
                padding: 9px;
            }
            QLabel#invoiceNumber { font-size: 27px; font-weight: 600; }
            QLabel#sectionTitle { font-size: 22px; font-weight: 600; }
            QLabel#muted { color: #707782; }
            QLabel#totalLabel { font-size: 17px; font-weight: 700; }
            QLabel#statValue { color: #714b67; font-size: 23px; font-weight: 700; }
            QWidget#inventoryInicio QLabel#pageTitle {
                font-size: 24px;
                font-weight: 700;
                color: #263648;
            }
            QWidget#inventoryInicio QLabel#mutedText {
                color: #7d8992;
            }
            QWidget#inventoryInicio QFrame#metricCard {
                background: #ffffff;
                border: 1px solid #e2e8eb;
                border-radius: 9px;
            }
            QWidget#inventoryInicio QLabel#metricValue {
                font-size: 24px;
                font-weight: 700;
                color: #263648;
            }
            QWidget#inventoryInicio QGroupBox {
                background: #ffffff;
                border: 1px solid #e2e8eb;
                border-radius: 9px;
                margin-top: 12px;
                padding: 14px 12px 12px;
                font-weight: 600;
            }
            QWidget#inventoryInicio QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 5px;
                color: #52616d;
            }
            QWidget#inventoryInicio QListWidget {
                background: #ffffff;
                alternate-background-color: #f8fafb;
                border: 1px solid #e2e8eb;
                border-radius: 7px;
                padding: 4px;
                outline: 0;
            }
            QWidget#inventoryInicio QListWidget::item {
                padding: 7px 5px;
                border-bottom: 1px solid #eff2f3;
            }
            QWidget#inventoryInicio QListWidget::item:selected {
                color: #1d574d;
                background: #e3f2ee;
            }
            QWidget#inventoryProductos QLabel#pageTitle {
                font-size: 24px;
                font-weight: 700;
                color: #263648;
            }
            QWidget#inventoryProductos QLabel#sectionTitle {
                font-size: 20px;
                font-weight: 600;
                color: #263648;
                padding: 3px 2px 6px;
            }
            QWidget#inventoryProductos QLabel#mutedText {
                color: #7d8992;
            }
            QWidget#inventoryProductos QPushButton[kind="primary"] {
                color: #ffffff;
                background: #765268;
                border: 1px solid #765268;
            }
            QWidget#inventoryProductos QPushButton[kind="primary"]:hover {
                background: #644357;
            }
            QWidget#inventoryProductos QPushButton[kind="danger"] {
                color: #a94646;
            }
            QWidget#inventoryProductos QPushButton[kind="danger"]:hover {
                background: #fff1f0;
                border: 1px solid #e8b7b2;
            }
            QWidget#inventoryProductos QLineEdit,
            QWidget#inventoryProductos QComboBox,
            QWidget#inventoryProductos QDoubleSpinBox,
            QWidget#inventoryProductos QSpinBox,
            QWidget#inventoryProductos QTextEdit {
                background: #ffffff;
                border: 1px solid #dce3e6;
                border-radius: 5px;
                selection-background-color: #168a75;    /* Tomo este color como referencia */
                padding: 3px 9px;
            }
            QWidget#inventoryProductos QLineEdit:focus,
            QWidget#inventoryProductos QComboBox:focus,
            QWidget#inventoryProductos QDoubleSpinBox:focus,
            QWidget#inventoryProductos QSpinBox:focus,
            QWidget#inventoryProductos QTextEdit:focus {
                border: 1px solid #168a75;
            }
            QWidget#inventoryProductos QTabWidget::pane {
                background: #ffffff;
                border: 1px solid #e2e8eb;
                border-radius: 7px;
                top: -1px;
            }
            QWidget#inventoryProductos QTabBar::tab {
                background: #eef1f2;
                color: #586671;
                border: 1px solid #e2e8eb;
                padding: 9px 13px;
                margin-right: 3px;
            }
            QWidget#inventoryProductos QTabBar::tab:selected {
                color: #263648;
                background: #ffffff;
                border-bottom-color: #ffffff;
            }
            QWidget#inventoryProductos QTableWidget,
            QWidget#inventoryProductos QListWidget {
                background: #ffffff;
                alternate-background-color: #f8fafb;
                border: 1px solid #e2e8eb;
                border-radius: 7px;
                padding: 4px;
                outline: 0;
            }
            QWidget#inventoryProductos QHeaderView::section {
                background: #f3f6f7;
                color: #60707c;
                border: none;
                border-bottom: 1px solid #e2e8eb;
                padding: 9px 7px;
                font-weight: 600;
            }
            QWidget#inventoryProductos QTableWidget::item {
                padding: 6px;
                border: none;
            }
            QWidget#inventoryProductos QTableWidget::item:selected,
            QWidget#inventoryProductos QListWidget::item:selected {
                color: #1d574d;
                background: #e3f2ee;
            }
            QWidget#inventoryProductos QListWidget::item {
                padding: 7px 5px;
                border-bottom: 1px solid #eff2f3;
            }
            QWidget#inventoryProductos QGroupBox {
                background: #ffffff;
                border: 1px solid #e2e8eb;
                border-radius: 9px;
                margin-top: 12px;
                padding: 14px 12px 12px;
                font-weight: 600;
            }
            QWidget#inventoryProductos QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 5px;
                color: #52616d;
            }

            QWidget QPushButton#btn_elim[kind="danger"]:disabled{
                color: #a7adb7;  /* gris para boton deshabilitado */
            }
            QWidget QPushButton#btn_elim[kind="danger"]:enabled {
                color: #a94646;  /* rojo para boton habilitado */
            }
            QWidget QPushButton#btn_elim[kind="danger"]:hover {
                background: #fff1f0;
                border: 1px solid #e8b7b2;
            }

            QWidget#inventoryVendors QLabel#pageTitle {
                font-size: 24px;
                font-weight: 700;
                color: #263648;
            }
            QWidget#inventoryVendors QPushButton[kind="primary"] {
                color: #ffffff;
                background: #765268;
                border: 1px solid #765268;
            }
            QWidget#inventoryVendors QPushButton[kind="primary"]:hover {
                background: #644357;
            }
            QWidget#inventoryVendors QPushButton[kind="danger"] {
                color: #a94646;
            }
            QWidget#inventoryVendors QPushButton[kind="danger"]:hover {
                background: #fff1f0;
                border: 1px solid #e8b7b2;
            }
            QWidget#inventoryVendors QLineEdit,
            QWidget#inventoryVendors QTextEdit {
                background: #ffffff;
                border: 1px solid #dce3e6;
                border-radius: 5px;
                selection-background-color: #168a75;
                padding: 3px 9px;
            }
            QWidget#inventoryVendors QLineEdit:focus,
            QWidget#inventoryVendors QTextEdit:focus {
                border: 1px solid #168a75;
            }
            QWidget#inventoryVendors QTableWidget,
            QWidget#inventoryVendors QListWidget {
                background: #ffffff;
                alternate-background-color: #f8fafb;
                border: 1px solid #e2e8eb;
                border-radius: 7px;
                padding: 4px;
                outline: 0;
            }
            QWidget#inventoryVendors QHeaderView::section {
                background: #f3f6f7;
                color: #60707c;
                border: none;
                border-bottom: 1px solid #e2e8eb;
                padding: 9px 7px;
                font-weight: 600;
            }
            QWidget#inventoryVendors QTableWidget::item {
                padding: 6px;
                border: none;
            }
            QWidget#inventoryVendors QTableWidget::item:selected,
            QWidget#inventoryVendors QListWidget::item:selected {
                color: #1d574d;
                background: #e3f2ee;
            }
        """)

    def _build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        top_bar = QFrame()
        top_bar.setObjectName("topBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(24, 8, 24, 8)
        mark = QLabel("App")
        mark.setObjectName("appMark")
        name = QLabel("Facturación")
        name.setObjectName("appName")
        top_layout.addWidget(mark)
        top_layout.addWidget(name)
        top_layout.addSpacing(14)
        self._nav_buttons: dict[str, QPushButton] = {}
        for page_name in self._page_names:
            button = QPushButton(page_name)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.clicked.connect(
                lambda checked=False, selected=page_name: self._select_page(selected)
            )
            self._nav_buttons[page_name] = button
            top_layout.addWidget(button)
        top_layout.addStretch(1)
        layout.addWidget(top_bar)

        self.pages = QStackedWidget()
        self._build_inicio_page()
        self._build_productos_page()
        self._build_invoice_page()
        self._build_dashboard_page()
        self._build_customers_page()
        self._build_vendors_page()
        self._build_reporting_page()
        self._build_configuration_page()
##        self._build_proveedores_page()
        layout.addWidget(self.pages, 1)

        self.setCentralWidget(root)
        self.statusBar().showMessage("Ready")
        self._select_page("Inicio")

    def _build_invoice_page(self) -> None:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(22, 16, 22, 18)
        page_layout.setSpacing(10)

        heading = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.new_button.clicked.connect(self._new_invoice)
        heading.addWidget(self.new_button)
        self.breadcrumb = QLabel("Factura N°")
        self.breadcrumb.setObjectName("linkButton")
        heading.addWidget(self.breadcrumb)
        heading.addWidget(QLabel(":"))
        self.invoice_sequence = QLabel("")
        heading.addWidget(self.invoice_sequence)
        heading.addStretch(1)
        self.payments_button = QPushButton("Payments\n0")
        self.payments_button.setObjectName("anotherprimaryButton")
        self.payments_button.setFixedHeight(45)
        self.payments_button.clicked.connect(self._show_payments)
        heading.addWidget(self.payments_button)
        heading.addStretch(1)
        self.record_position = QLabel("")
        self.record_position.setObjectName("muted")
        heading.addWidget(self.record_position)
        self.previous_button = QPushButton("‹")
        self.previous_button.setFixedWidth(34)
        self.previous_button.clicked.connect(lambda: self._move_invoice(-1))
        heading.addWidget(self.previous_button)
        self.next_button = QPushButton("›")
        self.next_button.setFixedWidth(34)
        self.next_button.clicked.connect(lambda: self._move_invoice(+1))
        heading.addWidget(self.next_button)
        page_layout.addLayout(heading)

        action_bar = QFrame()
        action_bar.setObjectName("actionBar")
        action_row = QHBoxLayout(action_bar)
        action_row.setContentsMargins(8, 4, 8, 4)
        action_row.setSpacing(6)
        self.print_send_button = QPushButton("Print && Send") ## Escapando caracter '&'
        self.print_send_button.setObjectName("primaryButton")
        self.print_send_button.setToolTip(
            "Post the invoice and open a print preview. Save it as a PDF to share."
        )
        self.print_send_button.clicked.connect(self._print_and_send)
        action_row.addWidget(self.print_send_button)
        self.pay_button = QPushButton("Pay")
        self.pay_button.setObjectName("primaryButton")
        self.pay_button.clicked.connect(self._pay_invoice)
        action_row.addWidget(self.pay_button)
        self.preview_button = QPushButton("Preview")
        self.preview_button.setObjectName("actionButton")
        self.preview_button.clicked.connect(self._preview_invoice)
        action_row.addWidget(self.preview_button)
        self.credit_note_button = QPushButton("Credit Note")
        self.credit_note_button.setObjectName("actionButton")
        self.credit_note_button.clicked.connect(self._create_credit_note)
        action_row.addWidget(self.credit_note_button)
        self.reset_button = QPushButton("Reset to Draft")
        self.reset_button.setObjectName("actionButton")
        self.reset_button.clicked.connect(self._reset_to_draft)
        action_row.addWidget(self.reset_button)
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("actionSaveButton")
        self.save_button.clicked.connect(self._save_current)
        action_row.addWidget(self.save_button)
        self.eliminar_button = QPushButton("Eliminar")
        self.eliminar_button.setObjectName("btn_elim")
        self.eliminar_button.setProperty("kind", "danger")
        self.eliminar_button.clicked.connect(self._elim_invoice)
        self.eliminar_button.setEnabled(False)
        action_row.addWidget(self.eliminar_button)
        action_row.addStretch(1)
        self.status_badge = InvoiceStatusIndicator()
        action_row.addWidget(self.status_badge)
        for button in (
            self.print_send_button,
            self.pay_button,
            self.preview_button,
            self.credit_note_button,
            self.reset_button,
            self.save_button,
        ):
            button.setFixedHeight(28)
        page_layout.addWidget(action_bar)

        card = QFrame()
        card.setObjectName("invoiceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 20, 24, 20)
        card_layout.setSpacing(14)
        document_type = QLabel("Customer Invoice")
        document_type.setObjectName("muted")
        self.document_type = document_type
        card_layout.addWidget(document_type)
        self.invoice_number = QLabel("")
        self.invoice_number.setObjectName("invoiceNumber")
        card_layout.addWidget(self.invoice_number)

        details = QGridLayout()
        details.setHorizontalSpacing(30)
        details.setVerticalSpacing(9)
        details.setColumnStretch(1, 2)
        details.setColumnStretch(3, 1)
        customer_label = QLabel("Customer")
        customer_label.setObjectName("muted")
        details.addWidget(customer_label, 0, 0, Qt.AlignmentFlag.AlignTop)
        self.customer_edit = QLineEdit()
        self.customer_edit.setPlaceholderText("Customer name")
        self.customer_edit.textEdited.connect(self._mark_dirty)
        details.addWidget(self.customer_edit, 0, 1)
        date_label = QLabel("Invoice Date")
        date_label.setObjectName("muted")
        details.addWidget(date_label, 0, 2)
        self.invoice_date_edit = self._date_edit()
        self.invoice_date_edit.dateChanged.connect(self._mark_dirty)
        details.addWidget(self.invoice_date_edit, 0, 3)

        address_label = QLabel("Address")
        address_label.setObjectName("muted")
        details.addWidget(address_label, 1, 0, Qt.AlignmentFlag.AlignTop)
        self.address_edit = QTextEdit()
        self.address_edit.setPlaceholderText("Billing address")
        self.address_edit.setMaximumHeight(78)
        self.address_edit.textChanged.connect(self._mark_dirty)
        details.addWidget(self.address_edit, 1, 1)
        terms_label = QLabel("Payment terms")
        terms_label.setObjectName("muted")
        details.addWidget(terms_label, 1, 2)
        self.terms_combo = QComboBox()
        self.terms_combo.addItems(["Immediate", "15 Days", "30 Days", "45 Days"])
        self.terms_combo.setCurrentText("30 Days")
        self.terms_combo.setObjectName("WEstilizados")
        self.terms_combo.currentTextChanged.connect(self._payment_terms_changed)
        details.addWidget(self.terms_combo, 1, 3)

        email_label = QLabel("Email")
        email_label.setObjectName("muted")
        details.addWidget(email_label, 2, 0)
        self.email_edit = QLineEdit()
        self.email_edit.setPlaceholderText("customer@example.com")
        self.email_edit.textEdited.connect(self._mark_dirty)
        details.addWidget(self.email_edit, 2, 1)
        due_label = QLabel("Due Date")
        due_label.setObjectName("muted")
        details.addWidget(due_label, 2, 2)
        self.due_date_edit = self._date_edit()
        self.due_date_edit.dateChanged.connect(self._mark_dirty)
        details.addWidget(self.due_date_edit, 2, 3)

        currency_label = QLabel("Currency")
        currency_label.setObjectName("muted")
        details.addWidget(currency_label, 3, 2)
        self.currency_combo = QComboBox()
        self.currency_combo.setObjectName("WEstilizados")
        self.currency_combo.addItems(list(CURRENCY_SYMBOLS))
        self.currency_combo.currentTextChanged.connect(self._mark_dirty)
        details.addWidget(self.currency_combo, 3, 3)
        card_layout.addLayout(details)

        self.tabs = QStackedWidget()
        self.tab_bar = QHBoxLayout()
        self.lines_tab_button = QPushButton("Info Factura")
        self.lines_tab_button.clicked.connect(lambda: self._select_invoice_tab(0))
        self.info_tab_button = QPushButton("mas info")
        self.info_tab_button.clicked.connect(lambda: self._select_invoice_tab(1))
        self.tab_bar.addWidget(self.lines_tab_button)
        self.tab_bar.addWidget(self.info_tab_button)
        self.tab_bar.addStretch(1)
        card_layout.addLayout(self.tab_bar)
        self.tabs.addWidget(self._build_lines_tab())
        self.tabs.addWidget(self._build_other_info_tab())
        card_layout.addWidget(self.tabs)
        page_layout.addWidget(card, 1)

        outer = QScrollArea()
        outer.setWidgetResizable(True)
        outer.setFrameShape(QFrame.Shape.NoFrame)
        outer.setWidget(page)
        self.pages.addWidget(outer)

    @staticmethod
    def _date_edit() -> QDateEdit:
        editor = QDateEdit()
        editor.setCalendarPopup(True)
        editor.setDisplayFormat("d/M/yyyy")
        editor.setObjectName("WEstilizados")
        return editor

    def _build_lines_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        self.lines_table = QTableWidget(0, 6)
        self.lines_table.setHorizontalHeaderLabels(
            ["Product", "Quantity", "Price", "Disc.%", "Taxes", "Amount"]
        )
        self.lines_table.setAlternatingRowColors(True)
        self.lines_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.lines_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        header = self.lines_table.horizontalHeader()
        header.setSectionResizeMode(0, header.ResizeMode.Stretch)
        header.setSectionResizeMode(1, header.ResizeMode.Fixed)
        header.setSectionResizeMode(2, header.ResizeMode.Fixed)
        header.setSectionResizeMode(3, header.ResizeMode.Fixed)
        header.setSectionResizeMode(4, header.ResizeMode.Fixed)
        header.setSectionResizeMode(5, header.ResizeMode.Fixed)
        self.lines_table.setColumnWidth(1, 92)
        self.lines_table.setColumnWidth(2, 125)
        self.lines_table.setColumnWidth(3, 82)
        self.lines_table.setColumnWidth(4, 82)
        self.lines_table.setColumnWidth(5, 135)
        self.lines_table.verticalHeader().setVisible(False)
        layout.addWidget(self.lines_table, 1)

        line_actions = QHBoxLayout()
        self.add_line_button = QPushButton("Add a line")
        self.add_line_button.setObjectName("linkButton")
        self.add_line_button.setStyleSheet("background-color: rgb(255, 71, 71);")
        self.add_line_button.clicked.connect(self._add_line)
        line_actions.addWidget(self.add_line_button)
        self.remove_line_button = QPushButton("Remove selected")
        self.remove_line_button.setObjectName("linkButton")
        self.remove_line_button.setStyleSheet("background-color: rgb(71, 255, 71);")
        self.remove_line_button.clicked.connect(self._remove_line)
        line_actions.addWidget(self.remove_line_button)
        line_actions.addStretch(1)
        layout.addLayout(line_actions)

        footer = QHBoxLayout()
        footer.setContentsMargins(10, 4, 10, 0)
        self.payment_note = QLabel("")
        self.payment_note.setWordWrap(True)
        self.payment_note.setObjectName("muted")
        self.payment_note.setMinimumWidth(280)
        footer.addWidget(self.payment_note, 1, Qt.AlignmentFlag.AlignTop)
        totals = QGridLayout()
        totals.setHorizontalSpacing(18)
        totals.setVerticalSpacing(5)
        totals.addWidget(QLabel("Untaxed Amount:"), 0, 0)
        self.untaxed_amount = QLabel("")
        self.untaxed_amount.setAlignment(Qt.AlignmentFlag.AlignRight)
        totals.addWidget(self.untaxed_amount, 0, 1)
        totals.addWidget(QLabel("Tax:"), 1, 0)
        self.tax_amount = QLabel("")
        self.tax_amount.setAlignment(Qt.AlignmentFlag.AlignRight)
        totals.addWidget(self.tax_amount, 1, 1)
        total_caption = QLabel("Total:")
        total_caption.setObjectName("totalLabel")
        totals.addWidget(total_caption, 2, 0)
        self.total_amount = QLabel("")
        self.total_amount.setObjectName("totalLabel")
        self.total_amount.setAlignment(Qt.AlignmentFlag.AlignRight)
        totals.addWidget(self.total_amount, 2, 1)
        footer.addLayout(totals)
        layout.addLayout(footer)
        return page

    def _build_other_info_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(20, 16, 20, 16)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(14)
        self.reference_edit = QLineEdit()
        self.reference_edit.textEdited.connect(self._mark_dirty)
        form.addRow("Customer Reference", self.reference_edit)
        self.notes_edit = QTextEdit()
        self.notes_edit.setPlaceholderText(
            "Payment instructions or additional invoice notes"
        )
        self.notes_edit.setMaximumHeight(130)
        self.notes_edit.textChanged.connect(self._mark_dirty)
        form.addRow("Terms & Notes", self.notes_edit)
        self.source_invoice_label = QLabel("—")
        form.addRow("Credit Note Origin", self.source_invoice_label)
        return page

    def _build_dashboard_page(self) -> None:
        self.dashboard_page, self.dashboard_layout = self._page_container(
            "Dashboard", "An overview of your customer invoicing."
        )
        self.pages.addWidget(self.dashboard_page)

    def _build_customers_page(self) -> None:
        page, layout = self._page_container(
            "Clientes", "Datos de clientes y de facturación extraídos de tus facturas."
        )
        self.customers_table = self._data_table(
            ["Cliente", "Direccion", "Facturas", "Pendiente"]
        )
        layout.addWidget(self.customers_table, 1)
        self.customers_page = page
        self.pages.addWidget(page)

    def _build_vendors_page(self) -> None:
        page, layout = self._page_container(
            "Proveedores",
            "Gestionar los contactos de los proveedores, los datos fiscales, las condiciones de pago y la moneda preferida.",
        )

        summary = QHBoxLayout()
        self.vendor_active_card = self._stat_card("Active suppliers", "0")
        self.vendor_archived_card = self._stat_card("Archived suppliers", "0")
        self.vendor_currency_card = self._stat_card("Currencies in use", "0")
        summary.addWidget(self.vendor_active_card)
        summary.addWidget(self.vendor_archived_card)
        summary.addWidget(self.vendor_currency_card)
        layout.addLayout(summary)

        toolbar = QHBoxLayout()
        self.vendor_search = QLineEdit()
        self.vendor_search.setPlaceholderText(
            "Search supplier, contact, email, phone, tax ID or address"
        )
        self.vendor_search.setClearButtonEnabled(True)
        self.vendor_search.textChanged.connect(self._refresh_vendors)
        toolbar.addWidget(self.vendor_search, 1)

        self.vendor_status_filter = QComboBox()
        self.vendor_status_filter.addItems(
            ["Active suppliers", "Archived suppliers", "All suppliers"]
        )
        self.vendor_status_filter.currentTextChanged.connect(self._refresh_vendors)
        toolbar.addWidget(self.vendor_status_filter)
        layout.addLayout(toolbar)

        actions = QHBoxLayout()
        self.add_vendor_button = QPushButton("New Vendor")
        self.add_vendor_button.setObjectName("primaryButton")
        self.add_vendor_button.clicked.connect(self._create_vendor)
        actions.addWidget(self.add_vendor_button)
        self.edit_vendor_button = QPushButton("Edit")
        self.edit_vendor_button.clicked.connect(self._edit_selected_vendor)
        self.edit_vendor_button.setEnabled(False)
        actions.addWidget(self.edit_vendor_button)
        self.archive_vendor_button = QPushButton("Archive")
        self.archive_vendor_button.clicked.connect(self._toggle_vendor_archive)
        self.archive_vendor_button.setEnabled(False)
        actions.addWidget(self.archive_vendor_button)
        self.eliminar_vendor_button = QPushButton("Eliminar")
        self.eliminar_vendor_button.clicked.connect(self._delete_selected_vendor)
        self.eliminar_vendor_button.setEnabled(False)
        self.eliminar_vendor_button.setProperty("kind", "danger")
        self.eliminar_vendor_button.setCursor(Qt.CursorShape.PointingHandCursor)
        actions.addWidget(self.eliminar_vendor_button)

        actions.addStretch(1)
        self.vendors_result_label = QLabel("")
        self.vendors_result_label.setObjectName("muted")
        actions.addWidget(self.vendors_result_label)
        layout.addLayout(actions)

        self.vendors_table = self._data_table(
            [
                "Supplier",
                "Contact",
                "Email",
                "Phone",
                "Tax ID",
                "Payment Terms",
                "Currency",
                "Status",
            ]
        )
        self.vendors_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.vendors_table.setColumnWidth(0, 180)
        self.vendors_table.setColumnWidth(1, 150)
        self.vendors_table.setColumnWidth(2, 190)
        self.vendors_table.setColumnWidth(3, 125)
        self.vendors_table.setColumnWidth(4, 125)
        self.vendors_table.setColumnWidth(5, 120)
        self.vendors_table.setColumnWidth(6, 80)
        self.vendors_table.itemSelectionChanged.connect(
            self._vendor_selection_changed
        )
        self.vendors_table.cellDoubleClicked.connect(
            lambda _row, _column: self._edit_selected_vendor()
        )
        layout.addWidget(self.vendors_table, 1)

        self.vendors_empty_label = QLabel(
            "No suppliers yet. Add a vendor to keep their business and payment "
            "details together."
        )
        self.vendors_empty_label.setObjectName("muted")
        self.vendors_empty_label.setWordWrap(True)
        self.vendors_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.vendors_empty_label)
        self.vendors_empty_label.hide()
        self._vendors_by_id: dict[int, Vendor] = {}

        page.setObjectName("inventoryVendors")
        self.pages.addWidget(page)

    def _build_reporting_page(self) -> None:
        page, layout = self._page_container(
            "Reporting", "Invoice totals grouped by status."
        )
        self.reporting_table = self._data_table(
            ["Status", "Invoices", "Untaxed", "Tax", "Total", "Outstanding"]
        )
        layout.addWidget(self.reporting_table, 1)
        self.reporting_page = page
        self.pages.addWidget(page)

    def _build_configuration_page(self) -> None:
        page, layout = self._page_container(
            "Configuration", "Company details printed on invoice previews."
        )
        form_card = QFrame()
        form_card.setObjectName("pageCard")
        form = QFormLayout(form_card)
        form.setContentsMargins(20, 20, 20, 20)
        self.company_name_edit = QLineEdit(
            self.database.get_setting("company_name", "My Company")
        )
        self.company_address_edit = QTextEdit(
            self.database.get_setting("company_address", "")
        )
        self.company_address_edit.setMaximumHeight(90)
        self.company_email_edit = QLineEdit(
            self.database.get_setting("company_email", "")
        )
        form.addRow("Company Name", self.company_name_edit)
        form.addRow("Address", self.company_address_edit)
        form.addRow("Email", self.company_email_edit)
        save_button = QPushButton("Save Configuration")
        save_button.setObjectName("primaryButton")
        save_button.clicked.connect(self._save_configuration)
        form.addRow("", save_button)
        layout.addWidget(form_card)
        layout.addStretch(1)
        self.pages.addWidget(page)

    def _build_inicio_page(self) -> None:
        self.inicio = DashboardPage(self.inventory_database)
        self.inicio.setObjectName("inventoryInicio")
        self.pages.addWidget(self.inicio)

    def _build_productos_page(self) -> None:
        self.productos = ProductPage(
            self.inventory_database,
            self._notify_inventory,
        )
        self.productos.setObjectName("inventoryProductos")
        self.pages.addWidget(self.productos)

    def _build_proveedores_page(self) -> None:
        pass

    def _refresh_inventory_supplier_data(self) -> None:
        selected_id = self.productos.supplier_combo.currentData()
        self.productos.refresh_suppliers(selected_id)
        self.productos.refresh_table(self.productos.current_id)
        self.inicio.refresh()

    def _notify_inventory(self, message: str, error: bool = False) -> None:
        self.statusBar().showMessage(message, 6000)
        if error:
            QMessageBox.critical(self, "Error", message)

    def closeEvent(self, event) -> None:
        self.inventory_database.close()
        super().closeEvent(event)

    @staticmethod
    def _page_container(title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 26, 28, 28)
        layout.setSpacing(14)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        note = QLabel(subtitle)
        note.setObjectName("muted")
        layout.addWidget(note)
        return page, layout

    @staticmethod
    def _data_table(headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def _select_page(self, name: str) -> None:
        if name != self._page_names[0] and self.pages.currentIndex() == 0:
            if not self._confirm_pending_changes()[0]:
                self._nav_buttons[self._page_names[0]].setChecked(True)
                return
        index = self._page_names.index(name)
        self.pages.setCurrentIndex(index)
        for page_name, button in self._nav_buttons.items():
            button.setChecked(page_name == name)
        if name != self._page_names[0]:
            self._refresh_pages()

    def _select_invoice_tab(self, index: int) -> None:
        self.tabs.setCurrentIndex(index)
        self.lines_tab_button.setChecked(index == 0)
        self.info_tab_button.setChecked(index == 1)

    def _refresh_pages(self) -> None:
        invoices = self.database.list_invoices()
        self._refresh_dashboard(invoices)
        self._refresh_customers(invoices)
        self._refresh_reporting(invoices)
        self._refresh_vendors()
        if hasattr(self, "inicio"):
            self.inicio.refresh()
        if hasattr(self, "productos"):
            self.productos.refresh_suppliers()
            self.productos.refresh_table(self.productos.current_id)
        if hasattr(self, "proveedores"):
            self.proveedores.refresh_table(self.proveedores.current_id) ## aqui, pendiente de eliminacion

    def _refresh_vendors(self, *_args: object) -> None:
        vendors = self.database.list_vendors()
        active = [vendor for vendor in vendors if vendor.is_active]
        archived = [vendor for vendor in vendors if not vendor.is_active]
        self._set_vendor_stat(self.vendor_active_card, str(len(active)))
        self._set_vendor_stat(self.vendor_archived_card, str(len(archived)))
        self._set_vendor_stat(
            self.vendor_currency_card,
            str(len({vendor.currency for vendor in active})),
        )

        status_filter = self.vendor_status_filter.currentText()
        if status_filter == "Active suppliers":
            candidates = active
        elif status_filter == "Archived suppliers":
            candidates = archived
        else:
            candidates = vendors

        query = self.vendor_search.text().strip().casefold()
        visible = [
            vendor
            for vendor in candidates
            if not query
            or query
            in " ".join(
                (
                    vendor.name,
                    vendor.contact_name,
                    vendor.email,
                    vendor.phone,
                    vendor.tax_id,
                    vendor.address,
                    vendor.payment_terms,
                    vendor.currency,
                    vendor.notes,
                )
            ).casefold()
        ]
        self._vendors_by_id = {
            vendor.id: vendor for vendor in vendors if vendor.id is not None
        }
        self.vendors_table.setRowCount(len(visible))
        for row, vendor in enumerate(visible):
            values = (
                vendor.name,
                vendor.contact_name or "—",
                vendor.email or "—",
                vendor.phone or "—",
                vendor.tax_id or "—",
                vendor.payment_terms,
                vendor.currency,
                "Active" if vendor.is_active else "Archived",
            )
            for column, value in enumerate(values):
                self._set_cell(self.vendors_table, row, column, value)
            item = self.vendors_table.item(row, 0)
            if item is not None:
                item.setData(Qt.ItemDataRole.UserRole, vendor.id)

        self.vendors_result_label.setText(
            f"{len(visible)} of {len(candidates)} supplier(s)"
        )
        self.vendors_empty_label.setText(
            "No suppliers yet. Add a vendor to keep their business and payment "
            "details together."
            if not vendors
            else "No suppliers match this search and status filter."
        )
        self.vendors_empty_label.setVisible(not visible)
        self._vendor_selection_changed()

    @staticmethod
    def _set_vendor_stat(card: QFrame, value: str) -> None:
        card_layout = card.layout()
        if card_layout is None:
            return
        value_item = card_layout.itemAt(1)
        if value_item is None:
            return
        value_label = value_item.widget()
        if isinstance(value_label, QLabel):
            value_label.setText(value)

    def _selected_vendor(self) -> Vendor | None:
        row = self.vendors_table.currentRow()
        if row < 0:
            return None
        item = self.vendors_table.item(row, 0)
        if item is None:
            return None
        vendor_id = item.data(Qt.ItemDataRole.UserRole)
        return self._vendors_by_id.get(vendor_id)

    def _vendor_selection_changed(self) -> None:
        vendor = self._selected_vendor()
        self.edit_vendor_button.setEnabled(vendor is not None)
        self.archive_vendor_button.setEnabled(vendor is not None)
        self.eliminar_vendor_button.setEnabled(vendor is not None)
        self.archive_vendor_button.setText(
            "Archive" if vendor is not None and vendor.is_active else "Restore"
        )

    def _create_vendor(self) -> None:
        self._edit_vendor_dialog()

    def _edit_selected_vendor(self) -> None:
        vendor = self._selected_vendor()
        if vendor is not None:
            self._edit_vendor_dialog(vendor)

    def _edit_vendor_dialog(self, vendor: Vendor | None = None) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("New Vendor" if vendor is None else f"Edit · {vendor.name}")
        form = QFormLayout(dialog)
        form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        name = QLineEdit(vendor.name if vendor is not None else "")
        name.setPlaceholderText("Legal or trading name")
        contact = QLineEdit(vendor.contact_name if vendor is not None else "")
        email = QLineEdit(vendor.email if vendor is not None else "")
        email.setPlaceholderText("accounts@supplier.com")
        phone = QLineEdit(vendor.phone if vendor is not None else "")
        tax_id = QLineEdit(vendor.tax_id if vendor is not None else "")
        address = QTextEdit(vendor.address if vendor is not None else "")
        address.setPlaceholderText("Street, city, region and country")
        address.setMaximumHeight(82)
        payment_terms = QComboBox()
        payment_terms.addItems(["Immediate", "15 Days", "30 Days", "45 Days"])
        payment_terms.setObjectName("WEstilizados")
        currency = QComboBox()
        currency.addItems(list(CURRENCY_SYMBOLS))
        currency.setObjectName("WEstilizados")
        notes = QTextEdit(vendor.notes if vendor is not None else "")
        notes.setPlaceholderText("Internal notes, delivery preferences or reminders")
        notes.setMaximumHeight(90)

        form.addRow("Supplier name *", name)
        form.addRow("Contact person", contact)
        form.addRow("Email", email)
        form.addRow("Phone", phone)
        form.addRow("Tax / registration ID", tax_id)
        form.addRow("Address", address)
        form.addRow("Payment terms", payment_terms)
        form.addRow("Preferred currency", currency)
        form.addRow("Internal notes", notes)
        if vendor is not None:
            payment_terms.setCurrentText(vendor.payment_terms)
            currency.setCurrentText(vendor.currency)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )

        def accept_if_valid() -> None:
            if not name.text().strip():
                QMessageBox.warning(dialog, "Supplier name required", "Enter a supplier name.")
                name.setFocus()
                return
            dialog.accept()

        buttons.accepted.connect(accept_if_valid)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        dialog.setMinimumWidth(520)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        saved_vendor = Vendor(
            id=vendor.id if vendor is not None else None,
            name=name.text(),
            contact_name=contact.text(),
            email=email.text(),
            phone=phone.text(),
            tax_id=tax_id.text(),
            address=address.toPlainText(),
            payment_terms=payment_terms.currentText(),
            currency=currency.currentText(),
            notes=notes.toPlainText(),
            is_active=vendor.is_active if vendor is not None else True,
        )
        try:
            self.database.save_vendor(saved_vendor)
        except (ValueError, sqlite3.Error, KeyError) as error:
            QMessageBox.critical(self, "Could not save vendor", str(error))
            return
        self._refresh_vendors()
        self.statusBar().showMessage(f"{saved_vendor.name} saved.", 4000)

    def _toggle_vendor_archive(self) -> None:
        vendor = self._selected_vendor()
        if vendor is None or vendor.id is None:
            return
        action = "restore" if not vendor.is_active else "archive"
        answer = QMessageBox.question(
            self,
            f"{action.title()} vendor",
            f"{action.title()} {vendor.name}? "
            "Archived suppliers remain available in the archived filter.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes.value:
            return
        try:
            self.database.set_vendor_archived(vendor.id, vendor.is_active)
        except (sqlite3.Error, KeyError) as error:
            QMessageBox.critical(self, "Could not update vendor", str(error))
            return
        self._refresh_vendors()
        self.statusBar().showMessage(f"{vendor.name} {action}.", 4000)

    def _delete_selected_vendor(self) -> None:
        vendor = self._selected_vendor()
        if vendor is None or vendor.id is None:
            return
        answer = QMessageBox.question(
            self,
            "Eliminar proveedor",
            f"¿Eliminar permanentemente a {vendor.name}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes.value:
            return
        try:
            self.database.delete_vendor(vendor.id)
        except (sqlite3.Error, KeyError) as error:
            QMessageBox.critical(self, "No se pudo eliminar el proveedor", str(error))
            return
        self._refresh_vendors()
        self.statusBar().showMessage(f"{vendor.name} eliminado.", 4000)

    def _refresh_dashboard(self, invoices: list[Invoice]) -> None:
        while self.dashboard_layout.count() > 2:
            item = self.dashboard_layout.takeAt(2)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        posted = [invoice for invoice in invoices if invoice.status != "Draft"]
        total_outstanding = sum(invoice.amount_due for invoice in posted)
        selected_currency = default_Currency
        if hasattr(self, "dashboard_currency_combo"):
            selected_currency = self.dashboard_currency_combo.currentText()
        self._dashboard_outstanding = total_outstanding
        cards = QHBoxLayout()
        cards.addWidget(self._stat_card("Invoices", str(len(invoices))))
        
        cards.addWidget(
            self._stat_card(
                "Posted", str(sum(invoice.status in ("Posted", ) for invoice in invoices))
            )
        )
        cards.addWidget(
            self._stat_card(
                "Paid", str(sum(invoice.status in ("Paid", ) for invoice in invoices))
            )
        )
        cards.addWidget(
            self._stat_card(
                "Draft", str(sum(invoice.status in ("Draft", ) for invoice in invoices))
            )
        )
        ## "Posted", str(sum(invoice.status in ("Posted", "Paid") for invoice in invoices))
        print(f"_refresh_dashboard:: {len(invoices)}\n\n")
        

        outstanding_card = QFrame()
        outstanding_card.setObjectName("pageCard")
        outstanding_layout = QVBoxLayout(outstanding_card)
        outstanding_caption = QLabel("Pendientes")
        outstanding_caption.setObjectName("muted")
        self._dashboard_outstanding_label = QLabel(
            money(total_outstanding, selected_currency)
        )
        self._dashboard_outstanding_label.setObjectName("statValue")
        outstanding_layout.addWidget(outstanding_caption)
        outstanding_layout.addWidget(self._dashboard_outstanding_label)
        cards.addWidget(outstanding_card)
        card_holder = QWidget()
        card_holder.setLayout(cards)
        self.dashboard_layout.addWidget(card_holder)

##
        self.dashboard_currency_combo = QComboBox()
        self.dashboard_currency_combo.addItems(list(CURRENCY_SYMBOLS))
        self.dashboard_currency_combo.setCurrentText(selected_currency)
        self.dashboard_currency_combo.setFixedWidth(75)
        self.dashboard_currency_combo.currentTextChanged.connect(self._update_currency)
        ##currency.currentText()
        ## currency_combo.setObjectName("sectionTitle")
        currency_selector = QWidget()
        currency_selector_layout = QHBoxLayout(currency_selector)
        currency_selector_layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel("Moneda Actual: ")
        label.setObjectName("sectionTitle")
        currency_selector_layout.addWidget(label)
        currency_selector_layout.addWidget(self.dashboard_currency_combo)
        currency_selector_layout.addStretch(1)
        self.dashboard_layout.addWidget(currency_selector)
##

        recent_label = QLabel("Facturas Recientes")
        recent_label.setObjectName("sectionTitle")
        self.dashboard_layout.addWidget(recent_label)
        table = self._data_table(["Numero", "Cliente", "Fecha", "Estado", "Total"])
        table.setRowCount(len(invoices))
        for row, invoice in enumerate(invoices):
            self._set_cell(table, row, 0, invoice.number)
            self._set_cell(table, row, 1, invoice.customer)
            self._set_cell(table, row, 2, invoice.invoice_date)
            self._set_cell(table, row, 3, invoice.status)
            self._set_cell(table, row, 4, money(invoice.total, invoice.currency))
        self.dashboard_layout.addWidget(table, 1)

    def _update_currency(self, currency: str) -> None:
        self._dashboard_outstanding_label.setText( money(self._dashboard_outstanding, currency) )

    @staticmethod
    def _stat_card(label: str, value: str) -> QFrame:
        card = QFrame()
        card.setObjectName("pageCard")
        layout = QVBoxLayout(card)
        caption = QLabel(label)
        caption.setObjectName("muted")
        amount = QLabel(value)
        amount.setObjectName("statValue")
        layout.addWidget(caption)
        layout.addWidget(amount)
        card.setMinimumHeight(92)
        return card

    def _refresh_customers(self, invoices: list[Invoice]) -> None:
        customers: dict[str, dict[str, object]] = {}
        for invoice in invoices:
            ## print(f"\n INVOICE : {invoice} \n\n, invoice.currency: {invoice.currency}, invoice.amount_due: {invoice.amount_due}")
            entry = customers.setdefault(
                invoice.customer,
                {
                    "address": invoice.address,
                    "count": 0,
                    "outstanding": defaultdict(float),
                },
            )
            entry["count"] = int(entry["count"]) + 1
            if invoice.status != "Draft":
                balances = entry["outstanding"]
                if isinstance(balances, defaultdict):
                    balances[invoice.currency] += invoice.amount_due
        self.customers_table.setRowCount(len(customers))
        ## print(f"_refresh_customers:: '{customers}' \n\n")
        for row, (name, entry) in enumerate(sorted(customers.items())):
            self._set_cell(self.customers_table, row, 0, name)
            self._set_cell(self.customers_table, row, 1, str(entry["address"]))
            self._set_cell(self.customers_table, row, 2, str(entry["count"]))
            balances = entry["outstanding"]
            ## print(balances, name, entry)
            balance_text = (
                " · ".join(
                    money(amount, currency)
                    for currency, amount in sorted(balances.items())
                )
                if isinstance(balances, defaultdict) and balances
                else money(0, default_Currency)
            )
            self._set_cell(self.customers_table, row, 3, balance_text)

    def _refresh_reporting(self, invoices: list[Invoice]) -> None:
        groups: dict[str, list[Invoice]] = defaultdict(list)
        for invoice in invoices:
            groups[invoice.status].append(invoice)
        statuses = ["Draft", "Posted", "Paid"]
        self.reporting_table.setRowCount(len(statuses))
        for row, status in enumerate(statuses):
            entries = groups[status]
            currency = entries[0].currency if entries else default_Currency
            self._set_cell(self.reporting_table, row, 0, status)
            self._set_cell(self.reporting_table, row, 1, str(len(entries)))
            self._set_cell(
                self.reporting_table,
                row,
                2,
                money(sum(invoice.untaxed_amount for invoice in entries), currency),
            )
            self._set_cell(
                self.reporting_table,
                row,
                3,
                money(sum(invoice.tax_amount for invoice in entries), currency),
            )
            self._set_cell(
                self.reporting_table,
                row,
                4,
                money(sum(invoice.total for invoice in entries), currency),
            )
            self._set_cell(
                self.reporting_table,
                row,
                5,
                money(sum(invoice.amount_due for invoice in entries), currency),
            )

    @staticmethod
    def _set_cell(table: QTableWidget, row: int, column: int, value: str) -> None:
        item = QTableWidgetItem(value)
        if column > 0:
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
            )
        table.setItem(row, column, item)

    def _save_configuration(self) -> None:
        self.database.set_setting("company_name", self.company_name_edit.text().strip())
        self.database.set_setting(
            "company_address", self.company_address_edit.toPlainText().strip()
        )
        self.database.set_setting("company_email", self.company_email_edit.text().strip())
        self.statusBar().showMessage("Company details saved.", 4000)

    def _show_invoice(self, invoice: Invoice) -> None:
        self._loading = True
        self.current_invoice = copy.deepcopy(invoice)
        self.invoice_number.setText(invoice.number or "New Invoice")
        self.invoice_sequence.setText(invoice.number or "New Invoice")
        self.document_type.setText(
            "Credit Note" if invoice.is_credit_note else "Customer Invoice"
        )
        self.customer_edit.setText(invoice.customer)
        self.address_edit.setPlainText(invoice.address)
        self.email_edit.setText(invoice.email)
        self.invoice_date_edit.setDate(self._to_qdate(invoice.invoice_date))
        self.due_date_edit.setDate(self._to_qdate(invoice.due_date))
        self.terms_combo.setCurrentText(invoice.payment_terms)
        self.currency_combo.setCurrentText(invoice.currency)
        self.reference_edit.setText(invoice.reference)
        self.notes_edit.setPlainText(invoice.notes)
        self.source_invoice_label.setText(invoice.reference if invoice.is_credit_note else "—")
        self.payment_note.setText(
            f"Payment is due within {invoice.payment_terms.lower()} from the date "
            "of the invoice.\n"
            + (invoice.notes or f"Please reference invoice number {invoice.number}.")
        )
        self._populate_lines(invoice.lines or [InvoiceLine()])
        self._loading = False
        self._dirty = False
        self._update_totals()
        self._update_invoice_actions()
        self._update_record_navigation()

    @staticmethod
    def _to_qdate(value: str) -> QDate:
        result = QDate.fromString(value, "d-M-yyyy") # "yyyy-MM-dd"
        return result if result.isValid() else QDate.currentDate()

    def _populate_lines(self, lines: list[InvoiceLine]) -> None:
        self.lines_table.setRowCount(0)
        for line in lines:
            row = self.lines_table.rowCount()
            self.lines_table.insertRow(row)
            product_panel = QWidget()
            product_layout = QVBoxLayout(product_panel)
            product_layout.setContentsMargins(8, 4, 8, 4)
            product_layout.setSpacing(3)
            product_edit = QLineEdit(line.product)
            product_edit.setPlaceholderText("Product")
            product_edit.setFrame(False)
            product_edit.setMinimumHeight(25) ### aqui
            description_edit = QLineEdit(line.description)
            description_edit.setPlaceholderText("Description")
            description_edit.setFrame(False)
            description_edit.setMinimumHeight(25) ### aqui
            description_edit.setStyleSheet("font-style: italic; color: #707782;")
            product_layout.addWidget(product_edit)
            product_layout.addWidget(description_edit)
            self.lines_table.setCellWidget(row, 0, product_panel)

            quantity = self._number_editor(line.quantity, 999999999, 2)
            price = self._number_editor(line.unit_price, 999999999, 2)
            discount = self._number_editor(line.discount, 100, 2)
            tax = self._number_editor(line.tax_rate, 100, 2)
            self.lines_table.setCellWidget(row, 1, quantity)
            self.lines_table.setCellWidget(row, 2, price)
            self.lines_table.setCellWidget(row, 3, discount)
            self.lines_table.setCellWidget(row, 4, tax)
            amount = QLabel("")
            amount.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.lines_table.setCellWidget(row, 5, amount)
            for editor in (product_edit, description_edit):
                editor.textEdited.connect(self._line_changed)
            for editor in (quantity, price, discount, tax):
                editor.valueChanged.connect(self._line_changed)
            self.lines_table.setRowHeight(row, 80) ### aqui
        self._set_invoice_editable(self.current_invoice.status == "Draft")

    @staticmethod
    def _number_editor(value: float, maximum: float, decimals: int) -> QDoubleSpinBox:
        editor = QDoubleSpinBox()
        editor.setRange(0, maximum)
        editor.setDecimals(decimals)
        editor.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        editor.setValue(value)
        return editor

    def _line_changed(self, *_args: object) -> None:
        self._mark_dirty()
        self._update_totals()

    def _mark_dirty(self, *_args: object) -> None:
        if not self._loading and self.current_invoice.status == "Draft":
            self._dirty = True
            self.save_button.setEnabled(True)

    def _set_invoice_editable(self, enabled: bool) -> None:
        for widget in (
            self.customer_edit,
            self.address_edit,
            self.email_edit,
            self.invoice_date_edit,
            self.due_date_edit,
            self.terms_combo,
            self.currency_combo,
            self.reference_edit,
            self.notes_edit,
            self.add_line_button,
            self.remove_line_button,
        ):
            widget.setEnabled(enabled)
        for row in range(self.lines_table.rowCount()):
            product_panel = self.lines_table.cellWidget(row, 0)
            if product_panel is not None:
                for editor in product_panel.findChildren(QLineEdit):
                    editor.setReadOnly(not enabled)
            for column in range(1, 5):
                editor = self.lines_table.cellWidget(row, column)
                if editor is not None:
                    editor.setEnabled(enabled)

    def _update_totals(self) -> None:
        invoice = self._collect_invoice() if hasattr(self, "customer_edit") else self.current_invoice
        if hasattr(self, "lines_table"):
            for row, line in enumerate(self._read_lines()):
                amount = self.lines_table.cellWidget(row, 5)
                if isinstance(amount, QLabel):
                    amount.setText(money(line.total * invoice.sign, invoice.currency))
        self.untaxed_amount.setText(money(invoice.untaxed_amount, invoice.currency))
        self.tax_amount.setText(money(invoice.tax_amount, invoice.currency))
        self.total_amount.setText(money(invoice.total, invoice.currency))

    def _read_lines(self) -> list[InvoiceLine]:
        lines: list[InvoiceLine] = []
        for row in range(self.lines_table.rowCount()):
            panel = self.lines_table.cellWidget(row, 0)
            if panel is None:
                continue
            text_edits = panel.findChildren(QLineEdit)
            product = text_edits[0].text().strip() if text_edits else ""
            description = text_edits[1].text().strip() if len(text_edits) > 1 else ""
            editors = [
                self.lines_table.cellWidget(row, column) for column in range(1, 5)
            ]
            numeric = [
                editor.value() if isinstance(editor, QDoubleSpinBox) else 0.0
                for editor in editors
            ]
            if product or description:
                lines.append(
                    InvoiceLine(
                        product=product,
                        description=description,
                        quantity=numeric[0],
                        unit_price=numeric[1],
                        discount=numeric[2],
                        tax_rate=numeric[3],
                    )
                )
        return lines

    def _collect_invoice(self) -> Invoice:
        invoice = copy.deepcopy(self.current_invoice)
        ## print("\n\n _collect_invoice", invoice.id)
        invoice.customer = self.customer_edit.text().strip()
        invoice.address = self.address_edit.toPlainText().strip()
        invoice.email = self.email_edit.text().strip()
        invoice.invoice_date = self.invoice_date_edit.date().toString("d-M-yyyy")
        invoice.due_date = self.due_date_edit.date().toString("d-M-yyyy")
        invoice.payment_terms = self.terms_combo.currentText()
        invoice.currency = self.currency_combo.currentText()
        invoice.reference = self.reference_edit.text().strip()
        invoice.notes = self.notes_edit.toPlainText().strip()
        invoice.lines = self._read_lines()
        return invoice

    def _update_invoice_actions(self) -> None:
        status = self.current_invoice.status
        self.credit_note_button.setText(
            "Reverse Credit Note"
            if self.current_invoice.is_credit_note
            else "Credit Note"
        )
        self.status_badge.set_status(status)
        self.pay_button.setEnabled(status == "Posted" and self.current_invoice.amount_due > 0)

        self.credit_note_button.setEnabled(
            self.current_invoice.id is not None
            and status in ("Posted", "Paid")
        )
        self.reset_button.setEnabled(status == "Posted")
        self.save_button.setEnabled(status == "Draft")
        self.eliminar_button.setEnabled(status == "Draft") ## aqui. Necesita revision
        self._set_invoice_editable(status == "Draft")

    def _update_record_navigation(self) -> None:
        ids = [invoice.id for invoice in self.database.list_invoices()]
        ids = [invoice_id for invoice_id in ids if invoice_id is not None]
        payments = (
            self.database.list_payments(self.current_invoice.id)
            if self.current_invoice.id is not None
            else []
        )
        self.payments_button.setText(f"Payments\n{len(payments)}")
        self.payments_button.setEnabled(bool(len(payments)))

        ## self.payments_button.setEnabled(self.current_invoice.id is not None) ## aqui
        if self.current_invoice.id in ids:
            index = ids.index(self.current_invoice.id)
            self.record_position.setText(f"{index + 1} / {len(ids)}")
            self.previous_button.setEnabled(index > 0)
            self.next_button.setEnabled(index < len(ids) - 1)
            ## print("_update_record_navigation", index, index < len(ids) - 1, index > 0)
        else:
            self.record_position.setText("New")
            self.previous_button.setEnabled(False)
            self.next_button.setEnabled(False)
            ## print("::_update_record_navigation::")

    def _confirm_pending_changes(self) -> list:
        if not self._dirty:
            print("\n\n _confirm_pending_changes::self._dirty:", self._dirty)
            return [True, QDialogButtonBox.StandardButton.Discard.value]
        choice = QMessageBox.question(self, "Unsaved changes",
            "Save changes to this invoice before leaving?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel
        )
        print("\n\n\n _confirm_pending_changes::choice", choice == QMessageBox.StandardButton.Save.value, choice, QMessageBox.StandardButton.Save.value)
        if choice == QMessageBox.StandardButton.Save.value:
            return [self._save_current(), choice]
        print("\n _confirm_pending_changes:: Save or Cancel!")
        return [choice == QMessageBox.StandardButton.Discard.value, choice]

    def _save_current(self) -> bool:
        invoice = self._collect_invoice()
        if not invoice.customer:
            QMessageBox.warning(self, "Customer required", "Enter a customer name.")
            return False
        if not invoice.lines or any(not line.product for line in invoice.lines):
            QMessageBox.warning(
                self, "Product required", "Add at least one product to the invoice."
            )
            return False
        try:
            self.database.save_invoice(invoice)
        except (ValueError, sqlite3.Error) as error:
            QMessageBox.critical(self, "Could not save invoice", str(error))
            return False
        self.current_invoice = invoice
        self._dirty = False
        self._show_invoice(invoice)
        self._refresh_pages()
        self.statusBar().showMessage(f"{invoice.number} saved.", 4000)
        self.save_button.setEnabled(False) ## aqui
        return True

    def _new_invoice(self) -> None:
        if hasattr(self, "pages") and self.pages.currentIndex() == 0:
            if not self._confirm_pending_changes()[0]:
                return
        today = QDate.currentDate()
        due = today.addDays(30)
        self._show_invoice(
            Invoice(
                invoice_date=today.toString("d-M-yyyy"),
                due_date=due.toString("d-M-yyyy"),
                payment_terms="30 Days",
                currency=default_Currency,
                status="Draft",
                lines=[InvoiceLine()],
            )
        )
        self._select_page("Facturación")

    def _elim_invoice(self) -> None:
        invoice = self.current_invoice
        if invoice.status != "Draft":
            return
        if invoice.id is None:
            title = "Descartar factura nueva"
            message = "¿Descartar la factura nueva que todavía no se guardó?"
        else:
            title = "Eliminar factura"
            message = (
                f"¿Eliminar permanentemente la factura {invoice.number}? "
                "Esta acción no se puede deshacer."
            )

        linked_invoices: list[tuple[int, str]] = []
        if invoice.id is not None:
            try:
                linked_invoices = self.database.list_linked_invoices(invoice.id)
            except (sqlite3.Error, KeyError) as error:
                QMessageBox.critical(
                    self, "No se pudieron consultar los documentos vinculados", str(error)
                )
                return

        if linked_invoices:
            linked_numbers = "\n".join(f"- {number}" for _, number in linked_invoices)
            title = "Desvincular documentos y eliminar factura"
            message = (
                f"Se DESVINCULARÁN explícitamente estos documentos de "
                f"{invoice.number}:\n\n{linked_numbers}\n\n"
                "Los documentos se conservarán y su referencia textual no cambiará. "
                "Después se eliminará la factura de origen. Esta acción no se puede "
                "deshacer. ¿Querés continuar?"
            )
        answer = QMessageBox.question(
            self,
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        print("\n\n\n answer:", answer, invoice.id)
        if answer != QMessageBox.StandardButton.Yes.value:
            return

        if invoice.id is not None:
            try:
                if linked_invoices:
                    self.database.delete_invoice_and_unlink(
                        invoice.id,
                        {linked_id for linked_id, _ in linked_invoices},
                    )
                else:
                    self.database.delete_invoice(invoice.id)
            except (ValueError, sqlite3.Error, KeyError) as error:
                QMessageBox.critical(self, "No se pudo eliminar la factura", str(error))
                return

        self._dirty = False
        invoices = self.database.list_invoices()
        if invoices:
            self._show_invoice(invoices[0])
        else:
            self._new_invoice()
        self._refresh_pages()
        self.statusBar().showMessage(
            f"Factura {invoice.number} eliminada."
            if invoice.id is not None
            else "Factura nueva descartada.",
            4000,
        )

    def _move_invoice(self, offset: int) -> None:
        p_chng = self._confirm_pending_changes()
        print("\n\n\n _move_invoice::state", p_chng)
        if not p_chng[0]:
            if p_chng[1] == QDialogButtonBox.StandardButton.Cancel.value:
                ## QMessageBox.critical(self, "_move_invoice", f"Fallo al mover el invoice ::{p_chng[0]}, {p_chng[1]}")
                return
            else:
                pass ## QDialogButtonBox.StandardButton.Save
        if p_chng[1] == QDialogButtonBox.StandardButton.Cancel.value:
            return
        print("\n _move_invoice::SAVE", QDialogButtonBox.StandardButton.Save)
        invoices = self.database.list_invoices()
        ids = [invoice.id for invoice in invoices]
        if self.current_invoice.id not in ids:
            return
        target = ids.index(self.current_invoice.id) + offset
        if 0 <= target < len(invoices):
            self._show_invoice(invoices[target])

    def _add_line(self) -> None:
        lines = self._read_lines()
        ## print("_add_line::", lines)
        lines.append(InvoiceLine())
        self._populate_lines(lines)
        self._mark_dirty()
        self._update_totals()

    def _remove_line(self) -> None:
        row = self.lines_table.currentRow()
        if row < 0:
            return
        lines = self._read_lines()
        if row < len(lines):
            lines.pop(row)
        self._populate_lines(lines or [InvoiceLine()])
        self._mark_dirty()
        self._update_totals()

    def _payment_terms_changed(self, terms: str) -> None:
        if not self._loading:
            days = TERM_DAYS.get(terms)
            if days is not None:
                self.due_date_edit.setDate(self.invoice_date_edit.date().addDays(days))
            self._mark_dirty()

    def _post_current(self) -> bool:
        if not self._save_current():
            return False
        if self.current_invoice.status == "Draft":
            try:
                self.database.post_invoice(self.current_invoice.id) # Modifico el 'status'
            except (ValueError, sqlite3.Error) as error:
                QMessageBox.critical(self, "Could not post invoice", str(error))
                return False
            self._show_invoice(self.database.get_invoice(self.current_invoice.id))
            self._refresh_pages()
        return True

    def _print_and_send(self) -> None:
        if self.current_invoice.status == "Draft" and not self._post_current():
            return
        self._open_print_preview(self._collect_invoice())

    def _preview_invoice(self) -> None:
        self._open_print_preview(self._collect_invoice())

    def _open_print_preview(self, invoice: Invoice) -> None:
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        preview = QPrintPreviewDialog(printer, self)
        document = QTextDocument()
        document.setHtml(self._invoice_html(invoice))
        preview.paintRequested.connect(lambda selected_printer: document.print_(selected_printer))
        preview.exec()

    def _invoice_html(self, invoice: Invoice) -> str:
        company = html.escape(self.database.get_setting("company_name", "My Company"))
        company_address = html.escape(
            self.database.get_setting("company_address", "")
        ).replace("\n", "<br>")
        customer = html.escape(invoice.customer)
        address = html.escape(invoice.address).replace("\n", "<br>")
        notes = html.escape(invoice.notes).replace("\n", "<br>")
        lines = "".join(
            "<tr>"
            f"<td>{html.escape(line.product)}<br><small>{html.escape(line.description)}</small></td>"
            f"<td>{line.quantity:.2f}</td>"
            f"<td>{money(line.unit_price, invoice.currency)}</td>"
            f"<td>{line.discount:.2f}%</td>"
            f"<td>{line.tax_rate:.2f}%</td>"
            f"<td>{money(line.total * invoice.sign, invoice.currency)}</td>"
            "</tr>"
            for line in invoice.lines
        )
        source = f"<p>Reference: {html.escape(invoice.reference)}</p>" if invoice.reference else ""
        return f"""
            <html><head><style>
                body {{ font-family: Arial, sans-serif; color: #242a35; }}
                h1 {{ font-size: 28px; margin-bottom: 4px; }}
                h2 {{ color: #714b67; margin-top: 30px; }}
                table {{ width: 100%; border-collapse: collapse; margin-top: 24px; }}
                th, td {{ border-bottom: 1px solid #dfe3e8; padding: 10px; text-align: left; }}
                th {{ background: #f5f6f8; }}
                .totals {{ margin-top: 20px; margin-left: auto; width: 320px; }}
                .grand {{ font-size: 18px; font-weight: bold; }}
            </style></head><body>
                <h2>{company}</h2><p>{company_address}</p>
                <h1>{html.escape(invoice.number or "New Invoice")}</h1>
                <p>{'Credit Note' if invoice.is_credit_note else 'Customer Invoice'} · {invoice.status}</p>
                <table><tr><td><b>Customer</b><br>{customer}<br>{address}</td>
                <td><b>Invoice Date</b><br>{html.escape(invoice.invoice_date)}<br><br>
                <b>Due Date</b><br>{html.escape(invoice.due_date)}</td></tr></table>
                <table><thead><tr><th>Product</th><th>Quantity</th><th>Price</th>
                <th>Disc.%</th><th>Taxes</th><th>Amount</th></tr></thead>
                <tbody>{lines}</tbody></table>
                {source}
                <table class="totals">
                <tr><td>Untaxed Amount</td><td>{money(invoice.untaxed_amount, invoice.currency)}</td></tr>
                <tr><td>Tax</td><td>{money(invoice.tax_amount, invoice.currency)}</td></tr>
                <tr class="grand"><td>Total</td><td>{money(invoice.total, invoice.currency)}</td></tr>
                <tr><td>Amount Due</td><td>{money(invoice.amount_due, invoice.currency)}</td></tr>
                </table><p>{notes}</p>
            </body></html>
        """

    def _pay_invoice(self) -> None:
        if self.current_invoice.id is None or self.current_invoice.status != "Posted":
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Register Payment")
        form = QFormLayout(dialog)
        amount = QDoubleSpinBox()
        amount.setDecimals(2)
        currency = QComboBox()
        currency.addItems(list(CURRENCY_SYMBOLS))
        currency.setCurrentText(self.current_invoice.currency)
        selected_currency = currency.currentText()
        symbol, factor = CURRENCY_SYMBOLS[selected_currency]
        amount_due = self.current_invoice.amount_due
        amount.setPrefix(f"{symbol} ")
        amount.setRange(0.01, max(amount_due * factor, 0.01))
        amount.setValue(amount_due * factor)

        def update_amount_currency(new_currency: str) -> None:
            nonlocal selected_currency
            old_factor = CURRENCY_SYMBOLS[selected_currency][1]
            new_symbol, new_factor = CURRENCY_SYMBOLS[new_currency]
            base_amount = amount.value() / old_factor
            maximum = amount_due * new_factor
            amount.setRange(0.01, max(maximum, 0.01))
            amount.setPrefix(f"{new_symbol} ")
            amount.setValue(min(base_amount * new_factor, maximum))
            selected_currency = new_currency

        currency.currentTextChanged.connect(update_amount_currency)
        method = QComboBox()
        method.addItems(["Bank", "Cash", "Card"])
        reference = QLineEdit()
        form.addRow("Amount", amount)
        form.addRow("Currency", currency)
        form.addRow("Payment Method", method)
        form.addRow("Reference", reference)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            payment_amount = round(
                amount.value() / CURRENCY_SYMBOLS[currency.currentText()][1],
                2,
            )
            self.database.record_payment(
                self.current_invoice.id,
                payment_amount,
                method.currentText(),
                reference.text(),
            )
        except (ValueError, sqlite3.Error) as error:
            QMessageBox.critical(self, "Could not record payment", str(error))
            return
        self._show_invoice(self.database.get_invoice(self.current_invoice.id))
        self._refresh_pages()
        self.statusBar().showMessage("Payment recorded.", 4000)

    def _show_payments(self) -> None:
        if self.current_invoice.id is None:
            QMessageBox.critical(self, "_show_payments", f"Fallo al cargar el payment: {self.current_invoice}")
            return
        payments = self.database.list_payments(self.current_invoice.id)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Payments · {self.current_invoice.number}")
        layout = QVBoxLayout(dialog)
        table = self._data_table(["Date", "Method", "Reference", "Amount"])
        table.setRowCount(len(payments))
        for row, payment in enumerate(payments):
            self._set_cell(table, row, 0, payment.payment_date)
            table.item(row, 0).setData(Qt.ItemDataRole.UserRole, payment.id)
            self._set_cell(table, row, 1, payment.method)
            self._set_cell(table, row, 2, payment.reference)
            self._set_cell(
                table,
                row,
                3,
                money(payment.amount, self.current_invoice.currency),
            )
        layout.addWidget(table)
        footer = QHBoxLayout()
        delete_button = QPushButton("Eliminar pago")
        delete_button.setEnabled(False)
        delete_button.clicked.connect(
            lambda: self._delete_selected_payment(dialog, table, delete_button)
        )
        table.itemSelectionChanged.connect(
            lambda: delete_button.setEnabled(bool(table.selectionModel().selectedRows()))
        )
        footer.addWidget(delete_button)
        footer.addStretch(1)
        close_button = QPushButton("Close")
        close_button.clicked.connect(dialog.accept)
        footer.addWidget(close_button)
        layout.addLayout(footer)
        dialog.resize(620, 320)
        dialog.exec()

    def _delete_selected_payment(self, dialog: QDialog, table: QTableWidget, delete_button: QPushButton) -> None:
        selected_rows = table.selectionModel().selectedRows()
        if not selected_rows:
            return
        payment_item = table.item(selected_rows[0].row(), 0)
        if payment_item is None:
            return
        payment_id = payment_item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(payment_id, int):
            return
        answer = QMessageBox.question(
            dialog,
            "Eliminar pago",
            "¿Querés eliminar este pago? Se actualizará el saldo de la factura.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes.value:
            return
        try:
            self.database.undo_payment(payment_id)
        except (KeyError, ValueError, sqlite3.Error) as error:
            QMessageBox.critical(dialog, "No se pudo eliminar el pago", str(error))
            return

        invoice_id = self.current_invoice.id
        if invoice_id is None:
            return
        self._show_invoice(self.database.get_invoice(invoice_id))
        self._refresh_pages()
        self.statusBar().showMessage("Pago eliminado y saldo actualizado.", 4000)
        delete_button.setEnabled(False)
        dialog.accept()

    def _create_credit_note(self) -> None:
        if self.current_invoice.id is None:
            QMessageBox.warning(
                self, "_create_credit_note", f"self.current_invoice.id: {self.current_invoice.id}."
            )
            return
        try:
            document = self.database.create_credit_note(self.current_invoice.id)
        except (ValueError, sqlite3.Error) as error:
            QMessageBox.critical(self, "Could not create credit document", str(error))
            return
        self._show_invoice(document)
        self._refresh_pages()
        message = (
            f"Credit note {document.number} created."
            if document.is_credit_note
            else f"Credit note reversed by {document.number}."
        )
        self.statusBar().showMessage(message, 5000)

    def _reset_to_draft(self) -> None:
        if self.current_invoice.id is None:
            return
        answer = QMessageBox.question(
            self,
            "Reset to Draft",
            "Reset this posted invoice to draft?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes.value:
            return
        try:
            self.database.reset_to_draft(self.current_invoice.id)
        except (ValueError, sqlite_error_types()) as error:
            QMessageBox.critical(self, "Could not reset invoice", str(error))
            return
        self._show_invoice(self.database.get_invoice(self.current_invoice.id))
        self._refresh_pages()
