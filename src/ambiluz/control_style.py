"""Shared controls for the dark theme, including dialogs and the setup wizard."""
from pathlib import Path


def control_style() -> str:
    """Return QSS for QApplication, with asset paths independent of the cwd."""
    icons = Path(__file__).resolve().with_name("controls").as_posix()
    return f"""
QSpinBox, QDoubleSpinBox, QComboBox {{
    min-height: 24px;
    padding: 4px 8px;
    color: #f2f4fc;
    background-color: #232530;
    border: 1px solid #495065;
    border-radius: 8px;
}}
QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: #767f99; }}
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: #ab9aff; }}
QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    background-color: #1b1d27;
    color: #9299af;
    border-color: #363b4b;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button, QComboBox::drop-down {{
    subcontrol-origin: padding;
    width: 28px;
    background-color: #34394b;
    border-left: 1px solid #535b71;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 7px;
    border-bottom: 1px solid #535b71;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 7px;
}}
QComboBox::drop-down {{
    subcontrol-position: center right;
    border-top-right-radius: 7px;
    border-bottom-right-radius: 7px;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover,
QComboBox::drop-down:hover {{ background-color: #4d5671; }}
QSpinBox::up-button:pressed, QDoubleSpinBox::up-button:pressed,
QSpinBox::down-button:pressed, QDoubleSpinBox::down-button:pressed,
QComboBox::drop-down:on {{ background-color: #5846a7; }}
QSpinBox::up-button:disabled, QDoubleSpinBox::up-button:disabled,
QSpinBox::down-button:disabled, QDoubleSpinBox::down-button:disabled,
QSpinBox::up-button:off, QDoubleSpinBox::up-button:off,
QSpinBox::down-button:off, QDoubleSpinBox::down-button:off,
QComboBox::drop-down:disabled {{ background-color: #292c39; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{icons}/up.svg");
    width: 14px;
    height: 9px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QComboBox::down-arrow {{
    image: url("{icons}/down.svg");
    width: 14px;
    height: 9px;
}}
QSpinBox::up-arrow:off, QDoubleSpinBox::up-arrow:off,
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled {{
    image: url("{icons}/up-muted.svg");
}}
QSpinBox::down-arrow:off, QDoubleSpinBox::down-arrow:off,
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled,
QComboBox::down-arrow:disabled {{
    image: url("{icons}/down-muted.svg");
}}
QCheckBox {{ spacing: 7px; }}
QCheckBox:disabled {{ color: #9299af; }}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border: 1px solid #838da9;
    border-radius: 5px;
    background-color: #232530;
}}
QCheckBox::indicator:checked, QCheckBox::indicator:indeterminate {{
    background-color: #6949db;
    border-color: #a693ff;
    image: url("{icons}/check.svg");
}}
QCheckBox::indicator:indeterminate {{ image: url("{icons}/partial.svg"); }}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color: #dfd8ff; }}
QCheckBox::indicator:disabled {{ background-color: #292c39; border-color: #555e76; }}
"""
