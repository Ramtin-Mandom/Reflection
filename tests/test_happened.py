"""When something happened, as far as the user's own words say it (`app/happened.py`), for notes and Mental State entries alike.
Synthetic sentences. The sub-agent's "time" and "date" are suggestions here: often wrong ones, and the words decide."""
import pytest

from app import happened, tense
from app import session_extract as ex

D = "2026-12-15"                                            # a Tuesday, the day of every message
# (message, quote or "" for all of it, the sub-agent's "time" and "date", the date that may be stored)
HOLDS = [                                                   # present, habit, plan: the day of the message
    ("I feel calm.", "", "now", "", D),
    ("There is a second Tom in my life now: the new chemistry teacher. He lent me his projector until the holidays.", "the new chemistry teacher", "now", D, D),
    ("I'm tired.", "", "now", "", D),
    ("I decided to apply for director.", "", "now", D, D),
    ("I promised Mira to repair her pram, but I haven't started yet.", "", "now", D, D),
    ("We start in February.", "", "now", D, D),
    ("I'll pay it back in April.", "", "now", D, D),
    ("I walk every evening.", "", "now", D, D),
    ("I've been tired for weeks.", "", "now", D, D),
    ("In August I felt numb for two weeks. Today I feel calm, the kids are asleep.", "Today I feel calm", "now", D, D),
    ("The deadline moved. It's 27 January now, not the 20th.", "It's 27 January now, not the 20th", "now", D, D),
    ("My sister is strict.", "", "unclear", "", D),
    ("Work is quiet and I like it.", "", "now", D, D),
    ("I hate Mondays.", "", "now", D, D),
    ("I'm moving to Porto in March.", "", "now", D, D),
    ("I will see the dentist on Thursday.", "", "now", D, D),
    ("The dentist appointment is on Thursday.", "", "now", D, D),
    ("I'm glad I stayed home.", "", "now", D, D),
    ("Leo is leaving in February.", "", "now", D, D),
    ("Since the move I can't focus.", "", "now", D, D),
    ("Whenever it rains my knee aches.", "", "now", D, D),
    ("I still haven't called Ada.", "", "now", D, D),
    ("I've been swimming since October.", "", "now", D, D),
    ("The course ended yesterday; I feel empty.", "I feel empty", "now", D, D),
    ("Kai promised to return it by Friday.", "", "now", D, D),
    ("I agreed to run the raffle.", "", "now", D, D),
    ("I'm calm now, but I was furious.", "I'm calm now", "now", D, D),
    ("Work was hard. Work is still hard.", "Work is still hard", "now", D, D),
    ("Being alone in the evening scares me.", "", "now", D, D),
    ("Walking helps me sleep.", "", "now", D, D),
    ("On Monday I start at the bakery.", "", "now", D, D),
    ("It is the first time I slept through.", "", "now", D, D),
    ("I meet Sam every Sunday.", "", "now", D, D),
    ("Worried about Jo.", "", "now", D, D),
    ("I'm reading the letter I got yesterday.", "", "now", D, D),
    ("Mateo cooks for me and I feel cared for.", "", "now", D, D),
    ("The kiln cracked. I'm gutted.", "I'm gutted", "now", D, D),
    ("Our shop closes in January.", "", "now", D, D),
    ("I would like to learn Dutch.", "", "now", D, D),
    ("I hope he comes on Friday.", "", "now", D, D),
    ("I feel nothing about the funeral.", "", "now", D, D),
    ("I will be 40 in May.", "", "now", D, D),
    ("Dad and I speak every week.", "", "now", D, D),
    ("I don't sleep. I didn't sleep.", "I don't sleep", "now", D, D),
    ("I am going to sell the boat; my wife agreed.", "I am going to sell the boat", "now", D, D),
    ("We have three cats.", "", "now", D, D),
    ("My sister is pregnant.", "", "unclear", "", D),
    ("Kim's flat is still empty since the fire.", "", "now", D, D),
    ("I realise that I miss the sea.", "", "now", D, D),
    ("Lately I can't concentrate.", "", "now", D, D),
    ("My rent went up on 1 December, and I am worried.", "I am worried", "now", D, D),
]
UNDATED = [                                                 # over, and nobody said when: no date, whatever was suggested
    ("I felt calm.", "", "now", D, ""),
    ("I felt calm.", "", "past", D, ""),
    ("I made her tea and felt calm.", "", "now", D, ""),
    ("There is a second Tom in my life now: the new chemistry teacher. He lent me his projector until the holidays.", "He lent me his projector until the holidays", "now", D, ""),
    ("I told Tom today that Sunday evenings are mine from now on. He said okay. I feel relieved.", "He said okay", "past", "", ""),
    ("I'm fine today. I lost my job.", "I lost my job", "now", D, ""),
    ("I asked Sam to hand over the cargo bike on Saturday so I can go to the concert.", "", "now", D, ""),
    ("I asked Sam to hand over the cargo bike on Saturday so I can go to the concert.", "", "past", "2026-12-12", ""),
    ("In December I felt lonely.", "", "past", "", ""),
    ("Last winter I was ill.", "", "past", "", ""),
    ("Years ago I worked at a bank.", "", "past", "2024", ""),
    ("I lent him the drill and yesterday he brought it back.", "I lent him the drill", "past", "2026-12-14", ""),
    ("I cried every evening.", "", "now", D, ""),
    ("I used to smoke.", "", "now", D, ""),
    ("I have sold the car.", "", "now", D, ""),
    ("Kit lent me five hundred for the February rent of the studio.", "", "now", D, ""),
    ("I once had a job I loved.", "", "past", "2019", ""),
    ("I start in 2031.", "", "past", "2031", ""),
    ("I was at the lake. It was cold.", "It was cold", "now", D, ""),
    ("I paid 200 for the hut. Wait, it was 250.", "it was 250", "now", D, ""),
    ("My landlord raised the rent.", "", "now", D, ""),
    ("Noor borrowed my ladder until spring.", "", "now", D, ""),
    ("I handed in my notice and felt light.", "", "now", D, ""),
    ("I drove my aunt to the clinic and was nervous the whole way.", "was nervous the whole way", "past", D, ""),
    ("Aisha has moved to Porto.", "", "now", D, ""),
    ("I had planned to swim, but I stayed home.", "", "now", D, ""),
    ("Yesterday the boiler broke.\n\nI sold my old bike.", "I sold my old bike", "now", D, ""),
    ("I usually sleep well, but I slept badly.", "I slept badly", "now", D, ""),
    ("I've finally finished the shed.", "", "now", D, ""),
    ("I finished the shed at last!", "", "now", D, ""),
    ("Leo said he's leaving in February.", "", "now", D, ""),
    ("We sang carols and I cried.", "", "now", D, ""),
    ("I cried when they sang.", "", "now", D, ""),
    ("I was going to call Ada, but I forgot.", "", "now", D, ""),
    ("I was in hospital from May until July.", "", "past", "2026-05", ""),
    ("She lent me the tent for the summer.", "", "past", "2026-07", ""),
    ("I was calm during the call.", "", "now", D, ""),
    ("I'm calm now, but I was furious.", "I was furious", "now", D, ""),
    ("Nothing helped.", "", "now", D, ""),
    ("Walking helped me sleep.", "", "now", D, ""),
    ("My mum's birthday was on Sunday. I baked her a cake.", "I baked her a cake", "now", D, ""),
    ("We used to meet every Sunday.", "", "past", "", ""),
    ("I had soup for lunch.", "", "now", D, ""),
    ("Had a fight with Jo.", "", "now", D, ""),
    ("Finished the taxes.", "", "now", D, ""),
    ("They let me hand in the paper early.", "", "now", D, ""),
    ("I read the letter from March.", "", "past", "2026-03", ""),
    ("Mateo cooked for me and I felt cared for.", "", "now", D, ""),
    ("Grandpa taught me chess when I was nine.", "", "past", "2005", ""),
    ("The kiln cracked. I'm gutted.", "The kiln cracked", "now", D, ""),
    ("I'd felt ill before the flight.", "", "now", D, ""),
    ("I hoped he'd come on Friday.", "", "now", D, ""),
    ("It rained all week and I hardly went out.", "", "now", D, ""),
    ("I passed!", "", "now", D, ""),
    ("I felt nothing at the funeral.", "", "now", D, ""),
    ("Dad and I spoke for an hour.", "", "now", D, ""),
    ("Dad and I spoke every week.", "", "now", D, ""),
    ("I don't sleep. I didn't sleep.", "I didn't sleep", "now", D, ""),
    ("I booked Rome for April.", "", "now", D, ""),
    ("We had three cats.", "", "now", D, ""),
    ("My sister is pregnant and told me on the phone.", "", "now", D, ""),
    ("I learned to swim as a child.", "", "past", "1995", ""),
    ("I hid the letter, that was a mistake.", "", "now", D, ""),
    ("I wept.", "", "now", D, ""),
    ("I swore I would never go back.", "", "now", D, ""),
    ("I realised that I miss the sea.", "", "now", D, ""),
    ("It took me months to forgive her.", "", "now", D, ""),
    ("I was tired lately.", "", "now", D, ""),
]
DATED = [                                                   # the words name the day
    ("I felt anxious yesterday.", "", "past", "2026-12-14", "2026-12-14"),
    ("I felt anxious yesterday.", "", "past", "", "2026-12-14"),
    ("I felt anxious yesterday.", "", "now", D, "2026-12-14"),
    ("I bought chalk today.", "", "now", D, D),
    ("Tired today.", "", "now", "", D),
    ("I told Tom today that Sunday evenings are mine from now on. He said okay. I feel relieved.", "He said okay", "now", D, D),
    ("I told Tom today that Sunday evenings are mine from now on. He said okay. I feel relieved.", "I feel relieved", "now", D, D),
    ("I looked on Wednesday. Couldn't help it.", "I looked on Wednesday", "past", "2026-12-09", "2026-12-09"),
    ("I looked on Wednesday. Couldn't help it.", "I looked on Wednesday", "now", D, "2026-12-09"),
    ("I washed the car and called Ben yesterday.", "I washed the car", "past", "2026-12-14", "2026-12-14"),
    ("I lent him the drill and yesterday he brought it back.", "yesterday he brought it back", "past", "2026-12-14", "2026-12-14"),
    ("I've sold the car today.", "", "now", D, D),
    ("At noon I was anxious before the talk with Ilse.", "At noon I was anxious", "now", D, D),
    ("Yesterday I went to the group and this time I drew. I felt nervous at first.", "I felt nervous at first", "past", "2026-12-14", "2026-12-14"),
    ("Yesterday I went to the group and this time I drew. I felt nervous at first.", "", "past", "2026-12-14", "2026-12-14"),
    ("I saw her on 3 December.", "", "past", "2026-12-03", "2026-12-03"),
    ("I felt proud after the concert on Saturday.", "", "past", "2026-12-12", "2026-12-12"),
    ("I finished it two hours ago.", "", "now", D, D),
    ("The dentist called this morning and I felt sick.", "I felt sick", "now", D, D),
    ("I handed in my notice this morning and felt light.", "", "now", D, D),
    ("I saw the dentist on Thursday.", "", "past", "2026-12-10", "2026-12-10"),
    ("I ran five kilometres on 9 December and today my legs hurt.", "I ran five kilometres on 9 December", "past", "2026-12-09", "2026-12-09"),
    ("I ran five kilometres on 9 December and today my legs hurt.", "today my legs hurt", "now", D, D),
    ("I ran five kilometres on 9 December and today my legs hurt.", "", "past", "2026-12-09", "2026-12-09"),
    ("Three weeks ago Ravi stopped calling. I miss him.", "I miss him", "now", D, D),
    ("Yesterday the boiler broke. The repairman came at once.", "The repairman came at once", "past", "2026-12-14", "2026-12-14"),
    ("I slept badly last night.", "", "past", "2026-12-14", "2026-12-14"),
    ("I got the keys on the 3rd of December.", "", "past", "2026-12-03", "2026-12-03"),
    ("I gave Oskar back his drill tonight.", "", "now", D, D),
    ("The course ended yesterday; I feel empty.", "The course ended yesterday", "past", "2026-12-14", "2026-12-14"),
    ("I was calm today.", "", "now", D, D),
    ("My mum's birthday was on Sunday. I baked her a cake.", "I baked her a cake", "past", "2026-12-13", "2026-12-13"),
    ("I started at the bakery on Monday.", "", "now", D, "2026-12-14"),
    ("Finished the taxes today.", "", "now", D, D),
    ("I felt anxious the day before yesterday.", "", "past", "2026-12-13", "2026-12-13"),
    ("Four days ago I felt proud, today I feel flat.", "I felt proud", "past", "2026-12-11", "2026-12-11"),
    ("Four days ago I felt proud, today I feel flat.", "today I feel flat", "now", D, D),
    ("I took the 14 July train.", "", "past", "2026-07-14", "2026-07-14"),
    ("I passed today!", "", "now", D, D),
    ("My team won the cup on 28 November.", "", "now", D, "2026-11-28"),
    ("At the funeral on Friday I felt nothing.", "", "past", "2026-12-11", "2026-12-11"),
    ("This afternoon I wept.", "", "now", D, D),
    ("Ollie broke his wrist on Saturday, he is home now.", "Ollie broke his wrist on Saturday", "past", "2026-12-12", "2026-12-12"),
    ("Ollie broke his wrist on Saturday, he is home now.", "", "past", "2026-12-12", "2026-12-12"),
    ("There was a storm last night and the fence fell.", "the fence fell", "past", "2026-12-14", "2026-12-14"),
]
PARTIAL = [                                                 # a month or a year, and never more than that
    ("I started the job in May 2024.", "", "past", "2024-05", "2024-05"),
    ("I started the job in May 2024.", "", "past", "2024-05-10", "2024-05"),
    ("I started the job last year.", "", "past", "2025", "2025"),
    ("Last summer I quit.", "", "past", "2026-07", "2026"),
    ("In March I felt lonely.", "", "past", "2026-03", "2026-03"),
    ("In December I felt lonely.", "", "past", "2025-12", "2025-12"),
    ("Last winter I was ill.", "", "past", "2025-12", "2025"),
    ("Two years ago I moved.", "", "past", "2024-12", "2024"),
    ("Two years ago I moved.", "", "now", D, "2024"),
    ("In May I decided to quit.", "", "past", "2026-05", "2026-05"),
    ("In August I felt numb for two weeks. Today I feel calm, the kids are asleep.", "In August I felt numb for two weeks", "past", "2026-08", "2026-08"),
    ("Viktor told me about the interrupting in August, not in September.", "", "past", "2026-08", "2026-08"),
    ("I lost it last week.", "", "past", "2026-12-08", "2026-12"),
    ("I started the job in May.", "", "past", "", "2026-05"),
    ("I was born in 1990.", "", "past", "1990", "1990"),
    ("When I moved in May, I felt lost.", "", "past", "2026-05", "2026-05"),
    ("Three weeks ago Ravi stopped calling. I miss him.", "Three weeks ago Ravi stopped calling", "past", "2026-11-24", "2026-11"),
    ("Yesterday the boiler broke. In spring I replaced the pump.", "In spring I replaced the pump", "past", "2026-04", "2026"),
    ("My brother and I argued before the wedding in June.", "", "past", "2026-06", "2026-06"),
    ("In 2019 I was in hospital.", "", "past", "2019", "2019"),
    ("In 2019 I was in hospital.", "", "past", "2019-06", "2019"),
    ("I told Priya about the accident last month.", "", "past", "2026-11", "2026-11"),
    ("Last year I quit smoking.", "", "now", D, "2025"),
    ("This year I quit smoking.", "", "past", "2026", "2026"),
    ("Our shop closed in January.", "", "past", "2026-01", "2026-01"),
    ("Our shop closed in January.", "", "now", D, "2026-01"),
    ("I gave up coffee two weeks ago.", "", "past", "2026-12-01", "2026-12"),
    ("I cancelled the trip to Rome in April.", "", "past", "2026-04", "2026-04"),
    ("I cancelled the trip to Rome in April.", "", "now", D, "2026-04"),
    ("Kim's flat burned down in 2021.", "", "past", "2021", "2021"),
]


def read(message, quote, says, date):
    at = message.index(quote)
    return happened.read(message, at, at + len(quote or message), D, "20:00", says, date)


@pytest.mark.parametrize("message, quote, says, date, want", HOLDS)
def test_what_holds_now_gets_the_day_of_the_message(message, quote, says, date, want):
    assert read(message, quote, says, date).date == want


@pytest.mark.parametrize("message, quote, says, date, want", UNDATED)
def test_what_is_over_gets_no_made_up_date(message, quote, says, date, want):
    assert read(message, quote, says, date).date == want == ""


@pytest.mark.parametrize("message, quote, says, date, want", DATED)
def test_a_stated_day_is_kept(message, quote, says, date, want):
    assert read(message, quote, says, date).date == want


@pytest.mark.parametrize("message, quote, says, date, want", PARTIAL)
def test_a_partial_date_stays_partial(message, quote, says, date, want):
    assert read(message, quote, says, date).date == want


@pytest.mark.parametrize("message, quote, kind", [
    ("I feel calm.", "", "present"), ("I felt calm.", "", "past"), ("I'll call the plumber.", "", "future"), ("I decided to call the plumber.", "", "future"),
    ("I call my aunt every Sunday.", "", "recurring"), ("I used to call my aunt.", "", "past"), ("Quiet evening.", "", "unclear"),
    ("I sold the car and I miss it.", "I miss it", "present"), ("I sold the car and I miss it.", "I sold the car", "past"),
    ("I will rest because I overdid it.", "", "future"), ("I fixed the gate, so the dog stays in.", "", "past")])
def test_the_kind_of_a_statement_comes_from_its_own_clause(message, quote, kind):
    assert read(message, quote, "now", D).kind == kind


@pytest.mark.parametrize("sentence, main", [
    ("i feel relieved", "present"), ("my unfinished letter is on the desk", "present"), ("i finished the letter", "past"), ("my boss scared me", "past"),
    ("since i moved i sleep badly", "present"), ("the bread i baked is dry", "present"), ("i've been tired", "perfect"), ("i've sold it", "done"), ("tired and cold", ""),
    ("my knees hurt", ""), ("i'm going to paint", "future"), ("i was going to paint", "past"), ("she read the menu", "past"), ("i read a lot", "present")])
def test_which_verb_speaks(sentence, main):
    assert tense.main(sentence, 0, len(sentence)) == main


# ---------------------------------------------------------------- the same rule for both kinds of memory

def both(message, quote, feeling, says="now", date=D):
    """(the date of the note, the day of the feeling) read from one message by the same suggestion."""
    f = ex.freeze([{"id": "t1", "seq": 1, "role": "user", "text": message, "created_utc": f"{D}T12:00:00+00:00"}], [{"id": "c", "name": "Life"}], [])
    item = {"source": "T1", "quote": quote, "time": says, "date": date}
    [o], _ = ex.parse_observations({"observations": [{**item, "text": quote, "title": "x", "category": "life_event", "event": "", "sections": ["C1"], "origin": "reported"}]}, f)
    [e], _ = ex.parse_feelings({"reports": [{**item, "feelings": [feeling], "about": "me", "certain": True}]}, f)
    return o["date"], e["fields"]["day"].replace("unknown", "")


@pytest.mark.parametrize("message, quote, feeling, date", [
    ("Noor called me a burden. I folded her laundry and felt calm.", "I folded her laundry and felt calm.", "calm", ""),
    ("I feel calm.", "I feel calm.", "calm", D), ("I fetched the tent and I'm proud.", "I'm proud", "proud", D),
    ("I felt anxious yesterday.", "I felt anxious yesterday.", "anxious", "2026-12-14"),
    ("This morning I felt hopeful.", "This morning I felt hopeful.", "hopeful", D),
    ("On 2 December I felt lonely.", "On 2 December I felt lonely.", "lonely", "2026-12-02"),
    ("The course ended yesterday; I feel empty and sad.", "I feel empty and sad", "sad", D)])
@pytest.mark.parametrize("says, suggested", [("now", D), ("past", D), ("unclear", ""), ("past", "2026-11-30")])
def test_a_note_and_a_feeling_from_the_same_words_agree(message, quote, feeling, date, says, suggested):
    note, felt = both(message, quote, feeling, says, suggested)
    assert note == felt
    # They name different days, or the message also tells of an earlier one, so it may be a story in the present: no date.
    doubt = says == "past" and (suggested != D or "yesterday" in message)
    assert note == ("" if doubt and date == D and "This morning" not in message else date)


@pytest.mark.parametrize("date", ["2027-01-04", "soon", "2026-13-01", None, 7])
def test_an_unusable_suggestion_is_nothing(date):
    f = ex.freeze([{"id": "t1", "seq": 1, "role": "user", "text": "I sorted the shed.", "created_utc": f"{D}T12:00:00+00:00"}], [{"id": "c", "name": "Life"}], [])
    found, _ = ex.parse_observations({"observations": [{"source": "T1", "quote": "I sorted the shed.", "text": "I sorted the shed.", "title": "x", "category": "life_event",
                                                        "event": "", "sections": ["C1"], "origin": "reported", "time": "past", "date": date}]}, f)
    assert [o["date"] for o in found] == [""]


def test_a_safety_concern_the_sub_agent_takes_for_a_current_one_stays_one():
    message = "I wanted to end my life."
    f = ex.freeze([{"id": "t1", "seq": 1, "role": "user", "text": message, "created_utc": f"{D}T12:00:00+00:00"}], [], [])
    item = {"source": "T1", "quote": message, "feelings": [], "about": "me", "certain": True, "date": ""}
    for says, when, day in (("now", "now", D), ("past", "past", "unknown"), ("unclear", "unclear", "unknown")):
        [e], _ = ex.parse_feelings({"reports": [{**item, "time": says}]}, f)
        assert (e["fields"]["safety_when"], e["fields"]["day"], e["status"]) == (when, day, "tentative")


@pytest.mark.parametrize("message, quote, date, want", [
    ("I told Tom about it today. He nodded. I feel relieved.", "I feel relieved.", D, D),        # reworded by the sub-agent: "I felt relieved after ..."
    ("I called the bank. I'm still nervous.", "I'm still nervous.", D, D),
    ("I sold the piano. I'm feeling light.", "I'm feeling light.", D, D),
    ("I told Tom about it today. I feel relieved.", "I feel relieved.", "", ""),                 # the sub-agent names no day
    ("I told Tom about it today. I feel relieved.", "I feel relieved.", "2026-12-10", ""),       # or another one
    ("I told Tom about it. I felt relieved.", "I felt relieved.", D, ""),                        # over, and no day was said
    ("Last Tuesday he shouted at me. I feel sick.", "I feel sick.", D, ""),                      # it may still be last Tuesday
    ("Years ago he shouted at me. So I'm furious.", "I'm furious.", D, ""),
    ("I'm on the bus and this man starts shouting.", "", D, ""),                                 # a story, or not
    ("So I'm standing there with the keys.", "", D, "")])
def test_a_present_feeling_that_the_sub_agent_calls_past(message, quote, date, want):
    assert read(message, quote, "past", date).date == want


# ---------------------------------------------------------------- a time behind a noun with "of", "for", "about" or "over"

@pytest.mark.parametrize("text, says, suggested, expected", [
    ("Leyla was angry about the cost of the piano today.", "past", D, D),
    ("Leyla was angry about the cost of the piano today.", "past", "", D),                       # the word is there, whatever the sub-agent says
    ("I gave Omar back the twenty francs for the museum pass today.", "past", D, D),
    ("I leaned both ladders against the back of the barn today.", "past", D, D),
    ("I hid the first draft of my poem today when Ada walked in.", "past", D, D),
    ("We argued over the colour of the door today.", "past", D, D),
    ("I passed the oral exam for the boating licence on 3 December.", "past", "2026-12-03", "2026-12-03"),
    ("I saw the last performance of the play on Friday.", "past", "2026-12-11", "2026-12-11"),
    ("I cried about the letter yesterday.", "past", "2026-12-14", "2026-12-14"),
    ("I finished the last page of the report two days ago.", "past", "2026-12-13", "2026-12-13"),
    ("I left the choir because of the noise in March 2024.", "past", "2024-03", "2024-03"),      # a month stays a month
    # The day belongs to something else, or nobody read it as the day of what is told.
    ("I was nervous about the talk on Friday.", "past", "2026-12-11", ""),
    ("I bought a dress for the wedding on Saturday.", "past", "2026-12-12", ""),
    ("I baked a cake for the party on 12 December.", "past", "2026-12-12", ""),
    ("I passed the oral exam for the boating licence on 3 December.", "past", "", ""),
    ("I passed the oral exam for the boating licence on 3 December.", "past", "2026-12-02", ""),
    ("The meeting of the board on Friday was cancelled.", "past", "2026-12-11", ""),
    ("I threw away the plans for today's walk.", "past", "", ""),
    ("I thought about yesterday.", "past", "2026-12-14", ""),
    ("I was glad that the end of the course was near.", "past", D, ""),
    ("I met a friend who told me of the fire on 3 December.", "past", "2026-12-03", ""),
])
def test_a_noun_before_the_time_neither_hides_nor_invents_a_date(text, says, suggested, expected):
    assert happened.read(text, 0, len(text), D, "20:00", says, suggested).date == expected


def test_a_firm_time_goes_before_one_behind_a_noun():
    text = "I bought the ticket yesterday for the show of the class today."
    assert happened.read(text, 0, len(text), D, "20:00", "past", D).date == "2026-12-14"
