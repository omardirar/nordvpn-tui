from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import re

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.widgets import (
    Button,
    Label,
    ListItem,
    ListView,
    RichLog,
    Static,
)
try:
    from textual.work import work
except Exception:  # Textual compatibility fallback
    try:
        from textual.worker import work  # type: ignore
    except Exception:
        from textual import work  # type: ignore

from nordtui.config.config import Config
from nordtui.core.nordvpn import NordVPNClient, NordVPNError, format_result
from nordtui.core.storage import RecentsStore
from nordtui.models.state import NordStatus

ListPrimaryEvent = getattr(ListView, "Highlighted", None)
if ListPrimaryEvent is None:
    # Older/newer Textual builds may expose only one of these events.
    ListPrimaryEvent = getattr(ListView, "Selected")
ListSecondaryEvent = getattr(ListView, "Selected", None)
if ListSecondaryEvent is ListPrimaryEvent:
    ListSecondaryEvent = None


class ValueListItem(ListItem):
    def __init__(self, label: str, value: str | None = None, classes: str | None = None) -> None:
        super().__init__(Label(label), classes=classes)
        self.value = value or label


class NordTUI(App[None]):
    CSS_PATH = "app.tcss"
    TITLE = "NordTUI"
    SUB_TITLE = "LazyVPN-like NordVPN terminal dashboard"

    BINDINGS = [
        Binding("1", "show_tab('recents')", "Recents"),
        Binding("2", "show_tab('location')", "Location"),
        Binding("3", "show_tab('special')", "Special"),
        Binding("4", "show_tab('logs')", "Logs"),
        Binding("q", "quick_connect", "Quick Connect"),
        Binding("d", "disconnect", "Disconnect"),
        Binding("r", "refresh", "Refresh"),
        Binding("ctrl+c", "quit", "Quit"),
    ]

    active_tab = reactive("recents")
    busy = reactive(False)

    def __init__(self, cfg: Config, palette: dict[str, str], **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.cfg = cfg
        self.palette = palette
        self.client = NordVPNClient()
        self.store = RecentsStore()
        self.status = NordStatus()
        self.all_countries: list[str] = []
        self.current_cities: list[str] = []
        self.current_groups: list[str] = []
        self.selected_country: str | None = None
        self.selected_location_value: str | None = None
        self.selected_special_value: str | None = None
        self.selected_recent_value: str | None = None
        self._pending_country_for_cities: str | None = None
        self._loaded_cities_country: str | None = None
        self._country_debounce_timer = None
        self._selection_sync_suspended = 0

    @staticmethod
    def _underlined_label(label: str) -> Text:
        return Text(label, style="underline")

    def compose(self) -> ComposeResult:
        u = self._underlined_label
        with Vertical(id="root"):
            with Horizontal(id="top-panel"):
                with Vertical(id="status-col", classes="block"):
                    yield Static("Disconnected", id="hero-status", classes="hero-title")
                    yield Static("Server: -", id="hero-server")
                    yield Static("Country/City: - / -", id="hero-location")
                    yield Static("IP: -", id="hero-ip")
                    yield Static("Tech/Protocol: - / -", id="hero-tech")
                    yield Static("Last update: -", id="hero-updated", classes="muted")
                with Vertical(id="actions-col", classes="block"):
                    yield Button(u("Quick Connect"), id="btn-connect")
                    yield Button(u("Disconnect"), id="btn-disconnect")
                    yield Button(u("Refresh"), id="btn-refresh")
                with Vertical(id="checks-col", classes="block"):
                    yield Static("System checks", classes="section-title")
                    yield Static("-", id="system-checks")

            with Vertical(id="bottom-panel", classes="block"):
                with Horizontal(id="tab-bar"):
                    yield Button(u("Recents"), id="tab-recents", classes="tab-btn")
                    yield Button(u("Location"), id="tab-location", classes="tab-btn")
                    yield Button(u("Special"), id="tab-special", classes="tab-btn")
                    yield Button(u("Logs"), id="tab-logs", classes="tab-btn")

                with Vertical(id="tab-recents-view", classes="tab-view"):
                    yield ListView(id="recents")
                    with Horizontal(classes="center-row"):
                        yield Button(u("Connect"), id="btn-connect-recent", disabled=True)

                with Vertical(id="tab-location-view", classes="tab-view"):
                    with Horizontal(id="location-grid"):
                        with Vertical(classes="location-col"):
                            yield Static("Countries", classes="section-title")
                            yield ListView(id="country-browser")
                        with Vertical(classes="location-col"):
                            yield Static("Cities", id="cities-title", classes="section-title")
                            yield Static("Select a country first", id="cities-placeholder", classes="cities-placeholder")
                            yield ListView(id="city-browser")
                    with Horizontal(classes="center-row"):
                        yield Button(u("Connect"), id="btn-connect-location", disabled=True)

                with Vertical(id="tab-special-view", classes="tab-view"):
                    yield ListView(id="special-browser")
                    with Horizontal(classes="center-row"):
                        yield Button(u("Connect"), id="btn-connect-special", disabled=True)

                with Vertical(id="tab-logs-view", classes="tab-view"):
                    with Horizontal(classes="actions"):
                        yield Button(u("Refresh status"), id="btn-log-refresh")
                        yield Button(u("Clear log"), id="btn-clear-log")
                    yield RichLog(id="logs", auto_scroll=True, wrap=True)

    def on_mount(self) -> None:
        self._apply_palette_variables()
        self.action_show_tab("recents")
        self._rebuild_city_browser()
        self._update_connect_buttons()
        self.set_interval(max(3, self.cfg.ui.refresh_interval_sec), self._tick_refresh)
        self.refresh_everything()

    def _apply_palette_variables(self) -> None:
        # Textual runtime variable APIs can differ across versions.
        try:
            self.styles.set_variable("background", self.palette["background"])
            self.styles.set_variable("surface", self.palette["panel"])
            self.styles.set_variable("surface-alt", self.palette["panel_alt"])
            self.styles.set_variable("text", self.palette["text"])
            self.styles.set_variable("muted", self.palette["muted"])
            self.styles.set_variable("accent", self.palette["accent"])
            self.styles.set_variable("success", self.palette["success"])
            self.styles.set_variable("warning", self.palette["warning"])
            self.styles.set_variable("error", self.palette["error"])
        except Exception:
            return

    def _tick_refresh(self) -> None:
        if not self.busy:
            self.refresh_status_and_checks()

    def action_show_tab(self, tab: str) -> None:
        known = {"recents", "location", "special", "logs"}
        if tab not in known:
            return
        self.active_tab = tab
        for item in known:
            self.query_one(f"#tab-{item}-view", Vertical).display = item == tab
            button = self.query_one(f"#tab-{item}", Button)
            button.set_class(item == tab, "tab-open")

    def action_refresh(self) -> None:
        self.refresh_everything()

    def action_quick_connect(self) -> None:
        self.run_connect(None, "quick")

    def action_disconnect(self) -> None:
        self.run_disconnect()

    @on(Button.Pressed, ".tab-btn")
    def tab_pressed(self, event: Button.Pressed) -> None:
        tab = event.button.id.replace("tab-", "") if event.button.id else ""
        if tab:
            self.action_show_tab(tab)

    @on(Button.Pressed, "#btn-connect")
    def _btn_connect(self) -> None:
        self.action_quick_connect()

    @on(Button.Pressed, "#btn-disconnect")
    def _btn_disconnect(self) -> None:
        self.action_disconnect()

    @on(Button.Pressed, "#btn-refresh")
    @on(Button.Pressed, "#btn-log-refresh")
    def _btn_refresh(self) -> None:
        self.action_refresh()

    @on(Button.Pressed, "#btn-clear-log")
    def _btn_clear_log(self) -> None:
        self.query_one("#logs", RichLog).clear()

    @on(Button.Pressed, "#btn-connect-location")
    def _btn_connect_location(self) -> None:
        attempts, label = self._attempts_from_location_value(self.selected_location_value)
        if attempts:
            self.append_log(f"Connecting to selected target: {label}")
            self.run_connect_with_fallback(attempts, "location", label)
        else:
            self.append_log("Select a country/city first.")

    @on(Button.Pressed, "#btn-connect-special")
    def _btn_connect_special(self) -> None:
        attempts, label = self._attempts_from_location_value(self.selected_special_value)
        if attempts:
            self.append_log(f"Connecting to selected target: {label}")
            self.run_connect_with_fallback(attempts, "group", label)
        else:
            self.append_log("Select a specialty server first.")

    @on(Button.Pressed, "#btn-connect-recent")
    def _btn_connect_recent(self) -> None:
        attempts, label = self._attempts_from_location_value(
            f"recent::{self.selected_recent_value}" if self.selected_recent_value else None
        )
        if attempts:
            self.run_connect_with_fallback(attempts, "recent", label)

    @on(ListPrimaryEvent, "#country-browser")
    def _country_primary_event(self, event: object) -> None:
        if self._selection_sync_suspended:
            return
        self._sync_country_selection(getattr(event, "item", None))

    @on(ListPrimaryEvent, "#city-browser")
    def _city_primary_event(self, event: object) -> None:
        if self._selection_sync_suspended:
            return
        self._sync_city_selection(getattr(event, "item", None))

    @on(ListPrimaryEvent, "#special-browser")
    def _special_primary_event(self, event: object) -> None:
        if self._selection_sync_suspended:
            return
        self._sync_special_selection(getattr(event, "item", None))

    if ListSecondaryEvent is not None:

        @on(ListSecondaryEvent, "#country-browser")
        def _country_secondary_event(self, event: object) -> None:
            if self._selection_sync_suspended:
                return
            self._sync_country_selection(getattr(event, "item", None))

        @on(ListSecondaryEvent, "#city-browser")
        def _city_secondary_event(self, event: object) -> None:
            if self._selection_sync_suspended:
                return
            self._sync_city_selection(getattr(event, "item", None))

        @on(ListSecondaryEvent, "#special-browser")
        def _special_secondary_event(self, event: object) -> None:
            if self._selection_sync_suspended:
                return
            self._sync_special_selection(getattr(event, "item", None))

    def _sync_country_selection(self, item: object | None) -> None:
        selected_item = item if isinstance(item, ListItem) else None
        value = self._item_value(item)
        if not value or not value.startswith("country::"):
            return
        country = value.removeprefix("country::")
        previous_country = self.selected_country
        if previous_country != country and self._loaded_cities_country != country:
            self.current_cities = []
            if self.selected_location_value and self.selected_location_value.startswith("city::"):
                self.selected_location_value = None
        self.selected_country = country
        self.selected_location_value = value
        self._apply_single_selection("#country-browser", selected_item, "selected-location-row")
        self._apply_single_selection("#city-browser", None, "selected-location-row")
        self._rebuild_city_browser()
        self._update_connect_buttons()
        self._queue_country_city_load(country)

    def _sync_city_selection(self, item: object | None) -> None:
        selected_item = item if isinstance(item, ListItem) else None
        value = self._item_value(item)
        if not value or not value.startswith("city::"):
            return
        payload = value.removeprefix("city::")
        country, _, _ = payload.partition("::")
        if country:
            self.selected_country = country
        self.selected_location_value = value
        country_item = self._find_list_item_by_value(
            "#country-browser",
            f"country::{country}" if country else None,
        )
        self._apply_single_selection("#country-browser", country_item, "selected-location-row")
        self._apply_single_selection("#city-browser", selected_item, "selected-location-row")
        self._update_connect_buttons()

    def _sync_special_selection(self, item: object | None) -> None:
        selected_item = item if isinstance(item, ListItem) else None
        value = self._item_value(item)
        if not value or not value.startswith("group::"):
            return
        self.selected_special_value = value
        self._apply_single_selection("#special-browser", selected_item, "selected-location-row")
        self._update_connect_buttons()

    @on(ListPrimaryEvent, "#recents")
    def _recents_primary_event(self, event: object) -> None:
        if self._selection_sync_suspended:
            return
        self._sync_recent_selection(getattr(event, "item", None))

    if ListSecondaryEvent is not None:

        @on(ListSecondaryEvent, "#recents")
        def _recents_secondary_event(self, event: object) -> None:
            if self._selection_sync_suspended:
                return
            self._sync_recent_selection(getattr(event, "item", None))

    def _sync_recent_selection(self, item: object | None) -> None:
        selected_item = item if isinstance(item, ListItem) else None
        value = self._item_value(item)
        if not value:
            return
        self.selected_recent_value = value
        self._apply_single_selection("#recents", selected_item, "selected-recent-row")
        self._update_connect_buttons()

    def _item_value(self, item: object | None) -> str | None:
        value_attr = getattr(item, "value", None)
        if isinstance(value_attr, str):
            return value_attr.strip()
        if isinstance(item, ListItem) and item.children:
            child = item.children[0]
            value = self._widget_text(child)
            if value:
                return value.strip()
        return None

    def _attempts_from_location_value(self, value: str | None) -> tuple[list[list[str]], str]:
        if not value:
            return ([], "")
        if value.startswith("recent::"):
            target = value.removeprefix("recent::")
            if target.startswith(("group::", "city::", "country::")):
                return self._attempts_from_location_value(target)
            matched_group = self._resolve_group_name(target)
            if matched_group:
                return self._attempts_from_location_value(f"group::{matched_group}")
            return ([[target]], self._humanize_name(target))
        if value.startswith("group::"):
            group = value.removeprefix("group::")
            slug = group.lower()
            spaced = group.replace("_", " ")
            attempts: list[list[str]] = [
                ["--group", group],
                ["--group", slug],
                ["--group", spaced],
                [group],
            ]
            return (attempts, self._humanize_name(group))
        if value.startswith("city::"):
            payload = value.removeprefix("city::")
            country, _, city = payload.partition("::")
            if country and city:
                return (
                    [[country, city], [f"{country} {city}"], [country]],
                    f"{self._humanize_name(country)} / {self._humanize_name(city)}",
                )
            if country:
                return ([[country]], self._humanize_name(country))
        if value.startswith("country::"):
            country = value.removeprefix("country::")
            return ([[country]], self._humanize_name(country))
        return ([[value]], self._humanize_name(value))

    def _display_country(self, country: str) -> str:
        return self._humanize_name(country)

    def _connect_country(self, country: str) -> str:
        # nordvpn list may include " - Virtual"; connect expects bare country.
        return country.split(" - ", 1)[0].strip()

    def _humanize_name(self, raw: str) -> str:
        return re.sub(r"\s+", " ", raw.replace("_", " ")).strip()

    def _sanitize_recent_target(self, raw: str) -> str | None:
        value = raw.strip()
        if not value:
            return None
        if value.lower() == "quick-connect":
            return None
        if value.startswith("group::"):
            return self._humanize_name(value.removeprefix("group::"))
        if value.startswith("country::"):
            return self._humanize_name(value.removeprefix("country::"))
        if value.startswith("city::"):
            payload = value.removeprefix("city::")
            country, _, city = payload.partition("::")
            if country and city:
                return f"{self._humanize_name(country)} / {self._humanize_name(city)}"
            return self._humanize_name(payload)
        if value.lower().startswith("--group "):
            value = value[8:]
        value = re.sub(r"^\s*group\s+", "", value, flags=re.IGNORECASE)
        value = self._humanize_name(value)
        return value or None

    def _target_key_from_connect_args(self, args: list[str]) -> str:
        if not args:
            return ""
        if args[0] == "--group" and len(args) >= 2:
            return f"group::{args[1]}"
        if len(args) >= 2 and not args[0].startswith("-"):
            return f"city::{args[0]}::{args[1]}"
        if len(args) >= 1 and not args[0].startswith("-"):
            return f"country::{args[0]}"
        return " ".join(args)

    def _resolve_group_name(self, label: str) -> str | None:
        normalized = self._humanize_name(label).lower()
        for group in self.current_groups:
            if self._humanize_name(group).lower() == normalized:
                return group
        return None

    def _queue_country_city_load(self, country: str) -> None:
        self.selected_country = country
        self._pending_country_for_cities = country
        try:
            if self._country_debounce_timer is not None:
                self._country_debounce_timer.stop()
        except Exception:
            pass
        self._country_debounce_timer = self.set_timer(0.2, self._flush_country_city_load)

    def _flush_country_city_load(self) -> None:
        country = self._pending_country_for_cities
        if not country:
            return
        if self._loaded_cities_country == country:
            return
        self.load_cities_servers(country)

    def _rebuild_country_browser(self) -> None:
        rows = [(self._display_country(country), f"country::{self._connect_country(country)}") for country in self.all_countries]
        self._set_country_items(rows)

    def _set_country_items(self, rows: list[tuple[str, str]]) -> None:
        lv = self.query_one("#country-browser", ListView)
        selected_country_value = f"country::{self.selected_country}" if self.selected_country else None
        available_values = {value for _, value in rows}
        if selected_country_value and selected_country_value not in available_values:
            self.selected_country = None
            if self.selected_location_value and self.selected_location_value.startswith(("country::", "city::")):
                self.selected_location_value = None
            selected_country_value = None
        matched_index: int | None = None
        with self._suspend_list_sync():
            lv.clear()
            for label, value in rows:
                lv.append(ValueListItem(label, value))
                if selected_country_value and value == selected_country_value:
                    matched_index = len(lv.children) - 1
        selected_item = None
        if matched_index is not None and 0 <= matched_index < len(lv.children):
            with self._suspend_list_sync():
                try:
                    lv.index = matched_index
                except Exception:
                    pass
            maybe_item = lv.children[matched_index]
            if isinstance(maybe_item, ListItem):
                selected_item = maybe_item
        self._apply_single_selection("#country-browser", selected_item, "selected-location-row")

    def _update_city_panel_state(self) -> None:
        title = "Cities"
        if self.selected_country:
            title = f"Cities ({self._humanize_name(self.selected_country)})"
        self.query_one("#cities-title", Static).update(title)
        placeholder = self.query_one("#cities-placeholder", Static)
        city_list = self.query_one("#city-browser", ListView)
        if self.selected_country:
            placeholder.display = False
            city_list.display = True
        else:
            placeholder.update("Select a country first")
            placeholder.display = True
            city_list.display = False

    def _rebuild_city_browser(self) -> None:
        self._update_city_panel_state()
        if not self.selected_country:
            self._set_city_items([])
            self._update_connect_buttons()
            return
        rows = [(self._humanize_name(city), f"city::{self.selected_country}::{city}") for city in self.current_cities]
        self._set_city_items(rows)
        self._update_connect_buttons()

    def _set_city_items(self, rows: list[tuple[str, str]]) -> None:
        lv = self.query_one("#city-browser", ListView)
        previous_value = self.selected_location_value if self.selected_location_value and self.selected_location_value.startswith("city::") else None
        matched_index: int | None = None
        with self._suspend_list_sync():
            lv.clear()
            for label, value in rows:
                lv.append(ValueListItem(label, value))
                if previous_value and value == previous_value:
                    matched_index = len(lv.children) - 1
        selected_item = None
        if matched_index is not None and 0 <= matched_index < len(lv.children):
            with self._suspend_list_sync():
                try:
                    lv.index = matched_index
                except Exception:
                    pass
            maybe_item = lv.children[matched_index]
            if isinstance(maybe_item, ListItem):
                selected_item = maybe_item
        elif self.selected_location_value and self.selected_location_value.startswith("city::"):
            self.selected_location_value = f"country::{self.selected_country}" if self.selected_country else None
        self._apply_single_selection("#city-browser", selected_item, "selected-location-row")

    def _rebuild_special_browser(self) -> None:
        rows = [(self._humanize_name(group), f"group::{group}") for group in self.current_groups]
        self._set_special_items(rows)

    def _set_special_items(self, rows: list[tuple[str, str]]) -> None:
        lv = self.query_one("#special-browser", ListView)
        previous_value = self.selected_special_value
        matched_index: int | None = None
        with self._suspend_list_sync():
            lv.clear()
            for label, value in rows:
                lv.append(ValueListItem(label, value))
                if previous_value and value == previous_value:
                    matched_index = len(lv.children) - 1
        selected_item = None
        if matched_index is not None and 0 <= matched_index < len(lv.children):
            with self._suspend_list_sync():
                try:
                    lv.index = matched_index
                except Exception:
                    pass
            maybe_item = lv.children[matched_index]
            if isinstance(maybe_item, ListItem):
                selected_item = maybe_item
        elif previous_value:
            self.selected_special_value = None
        self._apply_single_selection("#special-browser", selected_item, "selected-location-row")
        self._update_connect_buttons()

    def _widget_text(self, widget: object) -> str | None:
        # Textual APIs vary by version: Label may expose .text, Static may expose .renderable.
        text_attr = getattr(widget, "text", None)
        if isinstance(text_attr, str):
            return text_attr
        if isinstance(text_attr, Text):
            return text_attr.plain

        renderable = getattr(widget, "renderable", None)
        if isinstance(renderable, str):
            return renderable
        if isinstance(renderable, Text):
            return renderable.plain

        return None

    def _set_recents_rows(self, rows: list[tuple[str, str]]) -> None:
        lv = self.query_one("#recents", ListView)
        previous = self.selected_recent_value
        self.selected_recent_value = None
        matched_index: int | None = None
        with self._suspend_list_sync():
            lv.clear()
            for label, value in rows:
                lv.append(ValueListItem(label, value))
                if previous and previous == value:
                    matched_index = len(lv.children) - 1
        if matched_index is not None:
            with self._suspend_list_sync():
                try:
                    lv.index = matched_index
                    self.selected_recent_value = rows[matched_index][1]
                except Exception:
                    self.selected_recent_value = None
        selected_item = None
        if matched_index is not None and 0 <= matched_index < len(lv.children):
            maybe_item = lv.children[matched_index]
            if isinstance(maybe_item, ListItem):
                selected_item = maybe_item
        self._apply_single_selection("#recents", selected_item, "selected-recent-row")
        self._update_connect_buttons()

    @contextmanager
    def _suspend_list_sync(self):
        self._selection_sync_suspended += 1
        try:
            yield
        finally:
            self._selection_sync_suspended -= 1

    def _find_list_item_by_value(self, selector: str, expected_value: str | None) -> ListItem | None:
        if not expected_value:
            return None
        lv = self.query_one(selector, ListView)
        children = getattr(lv, "children", None)
        if not children:
            return None
        for child in children:
            if isinstance(child, ListItem) and self._item_value(child) == expected_value:
                return child
        return None

    def _update_connect_buttons(self) -> None:
        location_enabled = bool(
            self.selected_location_value and self.selected_location_value.startswith(("country::", "city::"))
        )
        special_enabled = bool(self.selected_special_value and self.selected_special_value.startswith("group::"))
        recent_enabled = bool(self.selected_recent_value)
        self.query_one("#btn-connect-location", Button).disabled = not location_enabled
        self.query_one("#btn-connect-special", Button).disabled = not special_enabled
        self.query_one("#btn-connect-recent", Button).disabled = not recent_enabled

    def _apply_single_selection(
        self, selector: str, selected_item: ListItem | None, selected_class: str
    ) -> None:
        lv = self.query_one(selector, ListView)
        children = getattr(lv, "children", None)
        if not children:
            return
        selected_index: int | None = None
        for index, child in enumerate(children):
            if isinstance(child, ListItem):
                child.set_class(False, "selected-location-row")
                child.set_class(False, "selected-recent-row")
                value = self._item_value(child)
                if selected_item is not None and child is selected_item and value:
                    child.set_class(True, selected_class)
                    selected_index = index
        with self._suspend_list_sync():
            try:
                lv.index = selected_index
            except Exception:
                if selected_index is None:
                    try:
                        lv.index = -1
                    except Exception:
                        pass

    def append_log(self, message: str) -> None:
        self.query_one("#logs", RichLog).write(message)

    def set_busy(self, value: bool, note: str | None = None) -> None:
        self.busy = value
        if note:
            self.append_log(note)

    def _update_system_checks(self, text: str) -> None:
        self.query_one("#system-checks", Static).update(text)

    def refresh_everything(self) -> None:
        self.refresh_status_and_checks()
        self.refresh_locations()
        self.refresh_recents()

    @work(thread=True, exclusive=True)
    def refresh_status_and_checks(self) -> None:
        self.call_from_thread(self.set_busy, True, "Working... refreshing status/checks")
        try:
            status = self.client.get_status()
            checks = self.client.check_system()
            self.call_from_thread(self._render_status, status)
            lines = [
                f"nordvpn binary: {'OK' if checks.nordvpn_exists else 'Missing'}",
                f"daemon: {'OK' if checks.daemon_reachable else 'Unavailable'}",
                f"login: {'OK' if checks.logged_in else 'Required'}",
                f"permissions: {'OK' if checks.user_can_access else 'Fix needed'}",
            ]
            if checks.notes:
                lines.append("")
                lines.extend(checks.notes)
            self.call_from_thread(self._update_system_checks, "\n".join(lines))
        except Exception as exc:
            self.call_from_thread(self.append_log, f"Status error: {exc}")
        finally:
            self.call_from_thread(self.set_busy, False)

    def _render_status(self, status: NordStatus) -> None:
        self.status = status
        self.query_one("#hero-status", Static).update(status.status_text)
        self.query_one("#hero-server", Static).update(f"Server: {status.server}")
        self.query_one("#hero-location", Static).update(f"Country/City: {status.country} / {status.city}")
        self.query_one("#hero-ip", Static).update(f"IP: {status.ip}")
        self.query_one("#hero-tech", Static).update(f"Tech/Protocol: {status.technology} / {status.protocol}")
        self.query_one("#hero-updated", Static).update(f"Last update: {datetime.now().strftime('%H:%M:%S')}")

    @work(thread=True)
    def refresh_locations(self) -> None:
        try:
            previous_country = self.selected_country
            countries = self.client.list_countries()
            groups = self.client.list_groups()
            self.all_countries = countries
            self.current_groups = groups
            available_countries = {self._connect_country(country) for country in countries}
            if previous_country and previous_country in available_countries:
                self.selected_country = previous_country
                if self._loaded_cities_country != previous_country:
                    self.current_cities = []
            else:
                self.current_cities = []
                self.selected_country = None
                self._loaded_cities_country = None
                self._pending_country_for_cities = None
                if self.selected_location_value and self.selected_location_value.startswith(("country::", "city::")):
                    self.selected_location_value = None
            self.call_from_thread(self._rebuild_country_browser)
            self.call_from_thread(self._rebuild_special_browser)
            self.call_from_thread(self._rebuild_city_browser)
            if self.selected_country and self._loaded_cities_country != self.selected_country:
                self.call_from_thread(self._queue_country_city_load, self.selected_country)
        except Exception as exc:
            self.call_from_thread(self.append_log, f"Locations refresh error: {exc}")

    @work(thread=True)
    def load_cities_servers(self, country: str) -> None:
        try:
            cities = self.client.list_cities(country)
            # Ignore stale worker results when user moved to another country.
            if self._pending_country_for_cities and country != self._pending_country_for_cities:
                return
            self.current_cities = cities
            self._loaded_cities_country = country
            self.call_from_thread(self._rebuild_city_browser)
        except Exception as exc:
            self.call_from_thread(self.append_log, f"City/group load error: {exc}")

    @work(thread=True)
    def refresh_recents(self) -> None:
        entries = self.store.load()
        rows: list[tuple[str, str]] = []
        seen: set[str] = set()
        for entry in entries:
            key = entry.target.strip()
            if not key or key.lower() == "quick-connect" or key in seen:
                continue
            seen.add(key)
            display = self._sanitize_recent_target(key)
            if not display:
                continue
            rows.append((f"{display}  {entry.timestamp.strftime('%Y-%m-%d %H:%M')}", key))
        self.call_from_thread(self._set_recents_rows, rows)

    @work(thread=True)
    def run_connect(self, target: str | None, kind: str) -> None:
        self.call_from_thread(self.set_busy, True, "Working... connecting")
        try:
            result = self.client.connect(target)
            if result.ok and target:
                key = self._target_key_from_connect_args([target])
                if key:
                    self.store.add(key, kind=kind)
            self.call_from_thread(self.append_log, format_result(result))
            self.call_from_thread(self.refresh_everything)
        except NordVPNError as exc:
            self.call_from_thread(self.append_log, f"Connect failed: {exc}")
        finally:
            self.call_from_thread(self.set_busy, False)

    @work(thread=True)
    def run_connect_with_fallback(
        self, attempts: list[list[str]], kind: str, display_target: str | None = None
    ) -> None:
        self.call_from_thread(self.set_busy, True, "Working... connecting")
        try:
            connected_target_key: str | None = None
            success = False
            for args in attempts:
                if not args:
                    continue
                result = self.client.connect_with_args(args)
                self.call_from_thread(self.append_log, format_result(result))
                if result.ok:
                    success = True
                    connected_target_key = self._target_key_from_connect_args(args)
                    break
            if connected_target_key:
                self.store.add(connected_target_key, kind=kind)
            elif success and display_target:
                cleaned = self._sanitize_recent_target(display_target)
                if cleaned:
                    self.store.add(cleaned, kind=kind)
            self.call_from_thread(self.refresh_everything)
        except NordVPNError as exc:
            self.call_from_thread(self.append_log, f"Connect failed: {exc}")
        finally:
            self.call_from_thread(self.set_busy, False)

    @work(thread=True)
    def run_disconnect(self) -> None:
        self.call_from_thread(self.set_busy, True, "Working... disconnecting")
        try:
            result = self.client.disconnect()
            self.call_from_thread(self.append_log, format_result(result))
            self.call_from_thread(self.refresh_everything)
        except NordVPNError as exc:
            self.call_from_thread(self.append_log, f"Disconnect failed: {exc}")
        finally:
            self.call_from_thread(self.set_busy, False)
