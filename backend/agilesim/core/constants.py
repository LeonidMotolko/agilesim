"""Named constants, so that no magic strings or numbers are repeated in the code."""

API_PREFIX = "/v1"

# Roles carried by access tokens.
ROLE_FACILITATOR = "facilitator"
ROLE_PARTICIPANT = "participant"

# HTTP headers.
HEADER_REQUEST_ID = "X-Request-ID"

# Codes of the stages of the Startup Flow scenario (rows of ``scenario_stages``).
STAGE_BACKLOG = "backlog"
STAGE_ANALYSIS = "analysis"
STAGE_DEVELOPMENT = "development"
STAGE_TESTING = "testing"
STAGE_DONE = "done"
WORK_STAGES = (STAGE_ANALYSIS, STAGE_DEVELOPMENT, STAGE_TESTING)

# Game rules of Startup Flow.
DICE_MIN = 1
DICE_MAX = 6
# The default number of days (a session chooses 1 to 30, 0017) and the classic end of Round 1;
# since 0017 Round 2 of a team starts on its day when the WIP limits were first switched on.
GAME_DAYS = 8
MIN_GAME_DAYS = 1
MAX_GAME_DAYS = 30
# The game timer: at most four hours, a long class (0018).
MAX_TIMER_MINUTES = 240
# The retrospective of a team (0020): after day 4 for 15 minutes in the scenario.
RETRO_AFTER_DAY = 4
RETRO_MINUTES = 15
MAX_RETRO_MINUTES = 120
FIRST_ROUND_LAST_DAY = 4  # days 1-4 are played without WIP limits in the classic schedule
DAY_ONE_PULL = 5  # the five most valuable cards are pulled on day 1
BLOCK_RELEASE_POINTS = 3  # full Development points that remove a BLOCKED marker
HELP_DIVISOR = 2  # help from another stage counts half, rounded down
# A Development roll of 6 counts as 7 after refactoring (US-14), so one spend can be 7 points.
SPEND_MAX = DICE_MAX + 1
ROLLS_PER_DAY = 3  # every team rolls the Analysis, Development and Testing die once a day

# Cards the facilitator writes (0017).
CARD_NUMBER_START = 101  # card numbers of the scenario start at ID-101
CARD_VALUE_MAX = 1000
CARD_WORK_MAX = 12  # squares of one stage
CARD_TITLE_MAX = 120
CARDS_BULK_MAX = 50

# Limits of input fields.
MIN_PASSWORD_LENGTH = 10
MAX_NAME_LENGTH = 60
JOIN_CODE_LENGTH = 6
