from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from src.settings.enums import UserRolesEnum as Role


class Search(StatesGroup):
    text = State()


class Dialog(StatesGroup):
    magnet = State()
    torrent = State()
    rename_torrent = State()
    rename_path = State()
    category_name = State()
    category_dir = State()
    category_dir_modify = State()
    setting = State()
    delete_batch = State()


def allowed(role: Role, step: str | None) -> bool:
    if step in {Dialog.magnet.state, Dialog.torrent.state,
                Dialog.rename_torrent.state, Dialog.rename_path.state}:
        return role in {Role.Manager, Role.Administrator}
    return role == Role.Administrator and step in {
        Dialog.category_name.state, Dialog.category_dir.state,
        Dialog.category_dir_modify.state, Dialog.setting.state, Dialog.delete_batch.state,
    }


async def begin(state: FSMContext, step: State, **payload) -> None:
    await state.clear()
    await state.set_data(payload)
    await state.set_state(step)
