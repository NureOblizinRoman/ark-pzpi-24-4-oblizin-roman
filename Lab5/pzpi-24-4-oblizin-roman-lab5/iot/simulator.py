import argparse
import json
import secrets
from dataclasses import asdict, dataclass
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


STATE_FILE = Path(__file__).with_name("simulator_state.json")


@dataclass
class State:
    server: str = "http://127.0.0.1:8000"
    feeder_id: int = 0
    device_key: str = ""
    bowl_grams: float = 0.0
    hopper_grams: float = 200.0
    grams_per_cycle: float = 5.0
    last_operation_id: str = ""
    pending_receipt: dict | None = None


def load_state():
    if not STATE_FILE.exists():
        return State()
    return State(**json.loads(STATE_FILE.read_text(encoding="utf-8")))


def save_state(state: State):
    STATE_FILE.write_text(
        json.dumps(asdict(state), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def api(state: State, method: str, path: str, data=None):
    body = None if data is None else json.dumps(data).encode("utf-8")
    request = Request(
        state.server.rstrip("/") + path,
        data=body,
        headers={
            "X-Device-Key": state.device_key,
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urlopen(request, timeout=5) as response:
            content = response.read().decode("utf-8")
            return response.status, json.loads(content) if content else None
    except HTTPError as exc:
        content = exc.read().decode("utf-8")
        return exc.code, json.loads(content) if content else None
    except URLError as exc:
        raise RuntimeError(f"Сервер недоступний: {exc.reason}") from exc


def upload_receipt(state: State):
    receipt = state.pending_receipt
    if receipt is None:
        return
    for phase in ("before", "after"):
        if receipt[f"{phase}_sent"]:
            continue
        status, response = api(
            state,
            "POST",
            "/measurements",
            {
                "command_id": receipt["command_id"],
                "phase": phase,
                "mass_grams": receipt[phase],
                "reliable": True,
            },
        )
        if status not in (201, 409):
            raise RuntimeError(f"Показ {phase}: HTTP {status}, {response}")
        receipt[f"{phase}_sent"] = True
        save_state(state)
    if receipt["reason"] != "completed" and not receipt["event_sent"]:
        status, response = api(
            state,
            "POST",
            "/events",
            {
                "feeder_id": state.feeder_id,
                "command_id": receipt["command_id"],
                "event_type": receipt["reason"],
                "details": receipt["operation_id"],
            },
        )
        if status != 201:
            raise RuntimeError(f"Подія: HTTP {status}, {response}")
        receipt["event_sent"] = True
        save_state(state)
    state.pending_receipt = None
    save_state(state)


def execute(state: State, command: dict, stop_after: int | None):
    operation_id = command["operation_id"]
    if operation_id == state.last_operation_id:
        print("Повтор команди відхилено:", operation_id)
        return
    target = float(command["requested_grams"])
    if target <= 0 or target > 100:
        print("Неприпустима маса порції:", target)
        return

    before = state.bowl_grams
    state.last_operation_id = operation_id
    save_state(state)
    reason = "completed"
    cycles = 0
    while state.bowl_grams - before < target and cycles < 30:
        if stop_after is not None and cycles >= stop_after:
            reason = "stop_button"
            break
        if state.hopper_grams <= 0:
            reason = "hopper_empty"
            break
        portion = min(state.grams_per_cycle, state.hopper_grams)
        state.bowl_grams += portion
        state.hopper_grams -= portion
        cycles += 1
    if cycles == 30 and state.bowl_grams - before < target:
        reason = "cycle_limit"
    save_state(state)

    state.pending_receipt = {
        "command_id": command["id"],
        "operation_id": operation_id,
        "before": round(before, 3),
        "after": round(state.bowl_grams, 3),
        "reason": reason,
        "before_sent": False,
        "after_sent": False,
        "event_sent": False,
    }
    save_state(state)
    upload_receipt(state)
    print(
        f"Команда {command['id']}: {before:.1f} -> "
        f"{state.bowl_grams:.1f} г, циклів: {cycles}, стан: {reason}"
    )


def main():
    parser = argparse.ArgumentParser(description="Симулятор годівниці PetFeeder")
    actions = parser.add_subparsers(dest="action", required=True)
    configure = actions.add_parser("configure")
    configure.add_argument("--server", default="http://127.0.0.1:8000")
    configure.add_argument("--feeder-id", type=int, required=True)
    configure.add_argument("--hopper-grams", type=float, default=200)
    configure.add_argument("--grams-per-cycle", type=float, default=5)
    run = actions.add_parser("run")
    run.add_argument("--stop-after", type=int)
    schedule = actions.add_parser("schedule")
    schedule.add_argument("--plan-index", type=int, default=0)
    actions.add_parser("tare")
    actions.add_parser("show")
    actions.add_parser("reset")
    args = parser.parse_args()
    state = load_state()

    if args.action == "configure":
        if args.feeder_id <= 0 or args.hopper_grams < 0:
            parser.error("Неприпустимі параметри годівниці")
        if args.grams_per_cycle <= 0:
            parser.error("Маса одного циклу має бути додатною")
        state = State(
            server=args.server,
            feeder_id=args.feeder_id,
            hopper_grams=args.hopper_grams,
            grams_per_cycle=args.grams_per_cycle,
            device_key=getpass("X-Device-Key: "),
        )
        save_state(state)
        print("Налаштування збережено")
    elif args.action == "tare":
        state.bowl_grams = 0.0
        save_state(state)
        print("Миску таровано")
    elif args.action == "show":
        print({key: value for key, value in asdict(state).items()
               if key != "device_key"})
    elif args.action == "reset":
        STATE_FILE.unlink(missing_ok=True)
        print("Налаштування відновлено за замовчуванням")
    else:
        if not state.device_key or state.feeder_id <= 0:
            parser.error("Спочатку виконайте configure")
        if state.pending_receipt is not None:
            upload_receipt(state)
            print("Попередній результат передано")
            return
        if args.action == "run":
            status, command = api(state, "GET", "/device/commands/next")
            if status != 200:
                raise RuntimeError(f"Отримання команди: HTTP {status}, {command}")
            if command is None:
                print("Очікуваних команд немає")
                return
            execute(state, command, args.stop_after)
        elif args.action == "schedule":
            status, plans = api(state, "GET", "/device/plans")
            if status != 200:
                raise RuntimeError(f"Отримання планів: HTTP {status}, {plans}")
            if not 0 <= args.plan_index < len(plans):
                parser.error("План з таким індексом відсутній")
            plan = plans[args.plan_index]
            operation_id = f"demo-{plan['id']}-{secrets.token_hex(4)}"
            status, command = api(
                state,
                "POST",
                "/device/commands",
                {
                    "operation_id": operation_id,
                    "feeder_id": state.feeder_id,
                    "plan_id": plan["id"],
                    "plan_version": plan["version"],
                    "requested_grams": plan["portion_grams"],
                    "source": "schedule",
                },
            )
            if status != 201:
                raise RuntimeError(f"Створення команди: HTTP {status}, {command}")
            execute(state, command, None)


if __name__ == "__main__":
    main()
