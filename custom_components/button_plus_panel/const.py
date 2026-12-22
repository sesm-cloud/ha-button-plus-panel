DOMAIN = "button_plus_panel"

CONTACTS = "contacts"
CONTACT_LABELS = "contact_labels"
ALARM_PANEL = "alarm_panel"
ALARM_SENSORS = "alarm_sensors"
WASTE_CALENDAR = "waste_calendar"
WASTE_LED = "waste_led"
WASTE_WALL_LED = "waste_wall_led"
WASTE_BUTTON = "waste_button"
PAGE_CONTROL = "page_control"
DELIVERY_MODE = "delivery_mode"
PRESENCE_MODE = "presence_mode"
TEMPERATURE_SENSOR = "temperature_sensor"

HOUSE_OUTPUT = "house_output"
SAFETY_OUTPUT = "safety_output"
INFO_OUTPUT = "info_output"
CLOCK_OUTPUT = "clock_output"
TEMPERATURE_OUTPUT = "temperature_output"
OUTPUTS = (HOUSE_OUTPUT, SAFETY_OUTPUT, INFO_OUTPUT)
DISPLAY_OUTPUTS = (*OUTPUTS, CLOCK_OUTPUT, TEMPERATURE_OUTPUT)
COUNTDOWN_OUTPUTS = {
    "yellow": "countdown_yellow",
    "residual": "countdown_residual",
    "paper": "countdown_paper",
    "organic": "countdown_organic",
    "bulky": "countdown_bulky",
}
COUNTDOWN_SORT = "countdown_sort"
WASTE_PREVIEW_TITLE = "waste_preview_title"
WASTE_PREVIEW_VALUE = "waste_preview_value"
WASTE_PREVIEW_OUTPUTS = (WASTE_PREVIEW_TITLE, WASTE_PREVIEW_VALUE)
OVERVIEW_BUTTON = "overview_button"
OVERVIEW_BACK_BUTTON = "overview_back_button"
OVERVIEW_STATUS_VALUE = "overview_status_value"
OVERVIEW_STATUS_ICON = "overview_status_icon"
OVERVIEW_STATUS_LED = "overview_status_led"
OVERVIEW_FRONT_DOOR = "overview_front_door"
OVERVIEW_LIGHT_LABELS = "overview_light_labels"
OVERVIEW_FLOORS = ("overview_upstairs", "overview_ground", "overview_basement")
OVERVIEW_ROW_OUTPUTS = tuple(
    (f"{floor}_contacts", f"{floor}_lights") for floor in OVERVIEW_FLOORS
)
OVERVIEW_PAGE = 3
OVERVIEW_TEXT_OUTPUTS = (OVERVIEW_STATUS_VALUE, *(key for row in OVERVIEW_ROW_OUTPUTS for key in row))
OVERVIEW_REQUIRED = (
    OVERVIEW_BUTTON, OVERVIEW_STATUS_LED, OVERVIEW_FRONT_DOOR, PAGE_CONTROL,
    *OVERVIEW_FLOORS, *OVERVIEW_TEXT_OUTPUTS,
)
ALL_OUTPUTS = (*DISPLAY_OUTPUTS, *COUNTDOWN_OUTPUTS.values(), *WASTE_PREVIEW_OUTPUTS, *OVERVIEW_TEXT_OUTPUTS)
