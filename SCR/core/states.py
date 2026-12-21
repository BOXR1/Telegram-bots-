from aiogram.fsm.state import State, StatesGroup


class GameStates(StatesGroup):
    quiz = State()
    scramble = State()
    memory = State()
    math = State()
    translation = State()
    riddle = State()
    tictactoe = State()
    rps = State()
    mahabis = State()
    truefalse = State()
    speed_typing = State()
    millionaire = State()
    crossword = State()
    duel = State()
    hotpotato = State()
    spy = State()
    quickdraw = State()
    confession = State()


class BroadcastStates(StatesGroup):
    waiting_message       = State()
    waiting_button_choice = State()
    waiting_button_text   = State()
    waiting_button_url    = State()
    waiting_button_color  = State()
    waiting_add_more      = State()
    waiting_confirm       = State()
    waiting_edit_list     = State()   # قائمة الأزرار للتعديل/الحذف
    waiting_edit_field    = State()   # اختيار الحقل المراد تعديله
    waiting_edit_text     = State()   # إدخال نص جديد لزر معين
    waiting_edit_url      = State()   # إدخال رابط جديد لزر معين
    waiting_edit_color    = State()   # اختيار لون جديد لزر معين


class PollBroadcastStates(StatesGroup):
    waiting_question = State()
    waiting_options = State()


class SuggestionStates(StatesGroup):
    waiting_suggestion = State()


class DecorationStates(StatesGroup):
    waiting_text = State()
    viewing_results = State()


class ChannelStates(StatesGroup):
    waiting_channel_input     = State()
    waiting_confess_post_text = State()
    waiting_welcome_msg       = State()
    waiting_farewell_msg      = State()
    waiting_milestone         = State()
    waiting_scheduled_msg     = State()
    waiting_scheduled_interval = State()


class RouletteStates(StatesGroup):
    waiting_title       = State()
    waiting_open_text   = State()
    waiting_winner_text = State()
    waiting_cancel_text = State()
    waiting_force_sub   = State()
