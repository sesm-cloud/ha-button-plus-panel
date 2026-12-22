# Button+ Panel for Home Assistant

Button+ Panel is a custom Home Assistant integration for a wall-mounted Button+.
It is intended to show the information you need when leaving home: open doors
and windows, alarm status, the next waste collection and active household modes.

The Button+ connects to Home Assistant through its existing MQTT discovery
integration. Panel mappings are configured in Home Assistant and are not part
of this repository.

## Development status

The first development pass covers the display. Gate, light and mode commands
are not enabled by this version. The panel is not a substitute for an alarm
panel or other safety equipment. During a network outage the display itself
may retain its last value, which is not an indication of current conditions.

## Installation

Add `https://github.com/sesm-cloud/ha-button-plus-panel` to the Home Assistant
Marketplace as a custom repository of type **Integration**, then install a
released version. Home Assistant 2026.12.2 or newer is required.

After installation, choose Button+ Panel under **Settings → Devices & services**.
Select three distinct MQTT-discovered Button+ display **value** entities: House,
Safety, and Waste / Modes. Configure the labels and placement of those items in
the Button+ itself. For the two-page layout, put Waste / Modes on page 2 and
select a fourth display value for the clock on page 1. To put the clock and
outside temperature side by side, use a fifth display value for temperature.
If you don't choose a separate temperature output, the clock field can still
show both values. Sources and outputs can be changed through **Reconfigure**.

For the home-page door and window status, select one or more existing Home
Assistant labels (for example `door` and `window`). A door or window contact
with at least one selected entity label is included once. Changes to
assignments take effect without restarting Home Assistant. If no labels are
selected, the manually configured contact list is used.

The optional floor overview uses page 3. On page 1, set the status button’s
top label to `Tür/Fenster` and assign its MQTT press event, center label and
front RGB LED. The LED is orange for open contacts, red while the front
door and another ground-floor contact are both open, and off when none are
known open. It does not latch. The optional back button returns to page 1.
Assign three Home Assistant floors and the left/right center labels for
rows 2–4: open contacts on the left, lights on the right. Optional light
labels narrow the count. The overview never switches household lights.
Configure the Button+ with page 3 before enabling the overview. The MQTT
page-control entity must allow page 3, and the six page-3 buttons need their
own center-label topics. You can then remove the redundant house-status
item from the visible layout, keeping its MQTT entity assigned in Home
Assistant for compatibility with existing panel configurations.
For icons instead of a count on the home-page button, use an MQTT text
entity that maps `mdi:door`, `mdi:window-open-variant`, `mdi:door-open` and
`?` to SVG on that button's `svg/set` topic, and enable the icon option.
Open doors take precedence over open windows. The floor rows still use counts.

For the optional reminder, select the waste calendar, an MQTT event entity for
the Info button and the corresponding MQTT RGB LED. An optional wall LED
mirrors its color and off state. The LED is only active from
18:00 to midnight on the day before collection. A long press acknowledges all
collections for the next day; the acknowledgement survives restarts.
Optionally select the panel's MQTT page number entity to switch between
pages 1 and 2 with a short press. Use a button whose event entity reports
`shortpress` and `longpress` rather than binding `click` to a second action.

On page 2, the five optional countdown fields can write to the center labels
of individual MQTT-discovered buttons. Put the waste type in each button's
static top label, without binding any actions to those page-2 buttons. The
front LEDs can be configured separately as color markers: yellow for
packaging, white for residual waste, blue for paper and green for organic
waste. The center label shows days until the next collection in the
calendar (today is `0`, no known event within 120 days is `–`). The countdown
does not add bulky waste to the page-1 LED reminder.

Enable **Sort the waste info page by next collection** to show the earliest
date first. All five positions need the Button+ MQTT discovery IDs for their
center label, top label and front RGB LED. Sorting changes the name, number
and color together; it does not bind or move button actions. Entries without
a known date appear last. Page-2 front LEDs use half brightness when the
pickup is more than three days away or no date is known.

Both pages refresh when a default-schema Button+ reports `online` on its
availability topic. A periodic refresh also restores unchanged display
values when a device does not report availability. Neither refresh replays
button actions or stores a last-known security status on the broker.

Optionally select the info button's MQTT top and center labels to show the
next regular collection on the home page (for example `Biomüll` and `2 Tage`).
Bulky waste remains on page 2. This only changes the labels: short press,
long press and the evening reminder continue to work as before.

Run the local checks with Python 3.14:

```sh
python -m pip install homeassistant==2026.12.2
python -m compileall -q custom_components tests
python -m unittest discover -s tests -v
```

Without Home Assistant installed, the presentation tests still run. The runtime
tests use a local Home Assistant instance with a recorded text service; they do
not connect to a broker or a device.
