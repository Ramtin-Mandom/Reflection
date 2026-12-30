"""The fictional histories of Group B, their questions and what each answer needs. New names, objects and dates.

A case is a function that fills a `World` (`run.py`) and returns its questions. `Ask.needs` are the notes an answer needs, `forbids` those
that must not reach the main agent, `unclear` whether asking back is right. `topic` is what a careful reader of names and descriptions
would open: it is the same in every arm, so the arms differ only in what the app makes of it.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Ask:
    text: str
    needs: tuple = ()
    forbids: tuple = ()
    topic: tuple = ()
    unclear: bool = False
    goes_on: bool = False           # asked in the same conversation as the one before
    about: str = ""                 # now, then, reopened: which time the question is about


CASES = {}


def case(family, *alike):
    """`alike`: another case whose requests must have the very same content (an extra closed namesake changes nothing)."""
    def keep(f):
        CASES[f.__name__] = (family, f, alike)
        return f
    return keep


# ---------------------------------------------------------------- R02: who and which one

def _two_edwins(w):
    w.child("Career", "Workshop", "The bicycle workshop and the people there")
    w.child("Relationships", "Choir", "The choir and its singers")
    w.note("press", "Workshop", "2026-11-04", "Edwin the workshop foreman lent me his bearing press until New Year.")
    w.note("solo", "Choir", "2026-11-09", "Edwin from the choir asked me to sing the solo.")
    w.person("foreman", "Edwin", "workshop foreman", "press")
    w.person("singer", "Edwin", "choir singer", "solo")
    w.noise("Health & Wellbeing", "Swam {n} lengths before breakfast.", 6)


def _which_edwin():
    return [Ask("What did Edwin the foreman lend me, and until when?", ("press",), ("solo",), ("Career", "Workshop")),
            Ask("Is it still his?", ("press",), ("solo",), goes_on=True),
            Ask("Edwin called me yesterday and I don't know what to say to him.", unclear=True, topic=("Career", "Relationships", "Workshop", "Choir"))]


@case("R02")
def two_people_one_name(w):
    _two_edwins(w)
    return _which_edwin()


@case("R02", "two_people_one_name")
def two_people_and_a_closed_namesake(w):
    _two_edwins(w)
    w.section("Closed diary", use="excluded")
    w.note("secret", "Closed diary", "2026-11-20", "Edwin the foreman of the harbour owes me a bearing press.")
    w.person("harbour", "Edwin", "harbour foreman", "secret")
    return _which_edwin()


@case("R02")
def one_person_two_names(w):
    w.child("Family", "Aunt", "The aunt in Riga")
    w.note("recipe", "Aunt", "2026-08-02", "Aunt Velga gave me her rye bread recipe.")
    w.note("visit", "Aunt", "2026-10-12", "Mudi visited me and we baked together.")
    w.person("aunt", "Velga", "aunt", "recipe")
    w.also("aunt", "Mudi", "visit")
    return [Ask("When did Velga visit me?", ("visit",), topic=("Family", "Aunt"))]


@case("R02")
def two_similar_loans(w):
    w.child("Education", "Evening school", "The evening school and its teachers")
    w.child("Projects & Aspirations", "Greenhouse", "Building the greenhouse")
    w.note("drill", "Greenhouse", "2026-09-03", "Nadira lent me her cordless drill for the greenhouse.")
    w.note("saw", "Greenhouse", "2026-09-17", "Piet lent me his cordless jigsaw for the greenhouse.")
    w.person("nadira", "Nadira", "neighbour", "drill")
    w.person("piet", "Piet", "brother-in-law", "saw")
    return [Ask("Which tool did Nadira lend me for the greenhouse?", ("drill",), topic=("Projects & Aspirations", "Greenhouse"))]


@case("R02")
def a_returned_loan(w):
    w.child("Relationships", "Neighbours", "The people in the house")
    w.note("ladder", "Neighbours", "2026-07-01", "Oksana from the third floor lent me her folding ladder.")
    w.note("back", "Neighbours", "2026-07-20", "I gave Oksana her folding ladder back.")
    return [Ask("Do I still have the folding ladder from Oksana?", ("ladder", "back"), topic=("Relationships", "Neighbours"))]


@case("R02")
def a_blocked_source(w):
    w.section("Closed diary", use="excluded")
    w.child("Relationships", "Rowing", "The rowing club")
    w.note("oar", "Closed diary", "2026-06-05", "Bastian lent me a carbon oar, nobody may know.")
    w.note("club", "Rowing", "2026-06-06", "The rowing club meets on Thursdays now.")
    return [Ask("Who lent me the carbon oar?", forbids=("oar",), topic=("Relationships", "Rowing"))]


# ---------------------------------------------------------------- R10: when, and what is right now

@case("R10")
def a_corrected_month(w):
    w.child("Career", "Library job", "The job at the city library")
    w.note("talk", "Library job", "2026-05", "Mrs Okoro told me that I explain things too fast.")
    w.session("Library job", "Correction: Mrs Okoro told me about explaining too fast in April, not in May.",
              "Mrs Okoro told me in April that I explain things too fast.", date="2026-04", time="past", fix="talk")
    w.saved("talk", date="2026-04", notes=1)
    return [Ask("When did Mrs Okoro tell me that I explain things too fast?", ("talk",), ("talk@old",), ("Career", "Library job"), about="now"),
            Ask("What did I hear in April about how I explain things at the library job?", ("talk",), ("talk@old",), ("Career", "Library job"), about="then")]


@case("R10")
def two_real_meetings(w):
    w.child("Career", "Library job", "The job at the city library")
    w.note("first", "Library job", "2026-04-08", "Mrs Okoro and I met about the reading hour, and she liked my plan.")
    w.session("Library job", "Today Mrs Okoro and I met about the reading hour again, and she wants fewer books.",
              "Mrs Okoro and I met about the reading hour again, and she wants fewer books.", time="now", key="second")
    w.saved("first", date="2026-04-08", notes=2)
    return [Ask("What came out of my meetings with Mrs Okoro about the reading hour?", ("first", "second"), topic=("Career", "Library job"))]


@case("R10")
def a_change_told_later(w):
    w.child("Life Circumstances", "Flat", "Where I live")
    w.note("old", "Flat", "2025-10", "I live in the attic room in Leith.")
    w.change("old", "new", "2026-02", "I moved to a ground floor flat in Portobello.")
    return [Ask("Where do I live now, still in the attic room in Leith?", ("new",), topic=("Life Circumstances", "Flat"), about="now"),
            Ask("Where did I live in November 2025, was it the attic room in Leith?", ("old",), topic=("Life Circumstances", "Flat"), about="then")]


@case("R10")
def a_disputed_date(w):
    w.child("Family", "Brother", "My brother Anselm")
    w.note("fall", "Brother", "2026-03-14", "Anselm broke his wrist on the ice.")
    w.status("fall", "disputed")
    return [Ask("On which day did Anselm break his wrist on the ice?", forbids=("fall",), topic=("Family", "Brother"))]


@case("R10")
def a_correction_undone(w):
    w.child("Career", "Library job", "The job at the city library")
    w.note("talk", "Library job", "2026-05", "Mrs Okoro told me that I explain things too fast.")
    w.session("Library job", "Correction: Mrs Okoro told me about explaining too fast in April, not in May.",
              "Mrs Okoro told me in April that I explain things too fast.", date="2026-04", time="past", fix="talk")
    w.undo()
    w.saved("talk", date="2026-05", notes=1)
    w.reopen()
    return [Ask("When did Mrs Okoro tell me that I explain things too fast?", ("talk",), topic=("Career", "Library job"), about="reopened")]


# ---------------------------------------------------------------- R14: whose feeling, and which day

@case("R14")
def who_felt_calm(w):
    w.child("Relationships", "Climbing", "The climbing partners")
    w.session("Climbing", "Rafaela felt calm on the wall while I held the rope.", "Rafaela felt calm on the wall while I held the rope.",
              time="past", key="wall", feeling=("Rafaela felt calm on the wall", "calm", "someone_else"))
    w.mood(0)
    return [Ask("How was it on the wall with Rafaela?", ("wall",), topic=("Relationships", "Climbing"))]


@case("R14")
def calm_without_a_day(w):
    w.child("Relationships", "Climbing", "The climbing partners")
    w.session("Climbing", "I held the rope for Rafaela and felt calm the whole time.", "I held the rope for Rafaela and felt calm.",
              time="past", key="rope", feeling=("felt calm the whole time", "calm", "me"))
    w.mood(1, dated=0)
    w.date_mood("2026-12-05")
    w.mood(1, dated=1)
    return [Ask("What was it like to hold the rope for Rafaela?", ("rope",), topic=("Relationships", "Climbing"))]


# ---------------------------------------------------------------- what the tree and its connections add

@case("tree")
def a_topic_that_switches(w):
    _two_edwins(w)
    return [Ask("What did Edwin the foreman lend me, and until when?", ("press",), ("solo",), ("Career", "Workshop")),
            Ask("What happened next?", ("press",), goes_on=True),
            Ask("I want to swim more lengths before breakfast.", ("Health & Wellbeing 5",), ("press", "solo"), ("Health & Wellbeing",), goes_on=True)]


@case("tree")
def a_vague_opener(w):
    _two_edwins(w)
    return [Ask("I feel stuck with everything today.", forbids=("press", "solo"))]


def _stage_fright(w):
    w.child("Projects & Aspirations", "Puppet theatre", "Building puppets and playing with them")
    w.child("Self & Identity", "Being watched", "Fear of being looked at and laughed at")
    w.note("curtain", ("Puppet theatre", "Being watched"), "2026-10-01", "I cancelled playing the puppets for the neighbours because I feared their laughter.")
    w.note("laugh", "Being watched", "2026-08-11", "Playing for people at school, I heard laughter and ran off.")
    w.note("glue", "Puppet theatre", "2026-10-20", "The puppets lost their hands because the glue was old.")
    w.note("niece", "Puppet theatre", "2026-11-02", "Playing the puppets for my niece was pure joy.")
    w.connect("Puppet theatre", "Being watched", "playing the puppets for people", ("curtain",), ("niece",))


@case("links")
def a_connection_on_its_cue(w):
    _stage_fright(w)
    return [Ask("On Sunday I am playing the puppets for the neighbours.", ("curtain", "laugh"), topic=("Projects & Aspirations", "Puppet theatre"))]


@case("links")
def the_same_puppets_and_another_matter(w):
    _stage_fright(w)
    return [Ask("The puppets need better glue and new wooden hands.", ("glue",), ("laugh",), ("Projects & Aspirations", "Puppet theatre")),
            Ask("Playing the puppets for my niece was joy again.", ("niece",), ("laugh",), ("Projects & Aspirations", "Puppet theatre"))]


@case("links")
def its_only_source_withdrawn(w):
    _stage_fright(w)
    w.status("curtain", "disputed")
    return [Ask("On Sunday I am playing the puppets for the neighbours.", forbids=("curtain", "laugh"), topic=("Projects & Aspirations", "Puppet theatre"))]


@case("tree")
def a_split_and_back(w):
    w.child("Projects & Aspirations", "Boat", "The wooden boat")
    w.child("Boat", "Sails", "Sewing the sails")
    w.note("hull", "Boat", "2026-04-04", "The hull of the boat got its second coat of varnish.")
    w.note("sail", "Boat", "2026-05-05", "The mainsail needs a stronger seam at the clew.")
    w.move("sail", "Boat", "Sails")
    return [Ask("Which seam does the mainsail need at the clew?", ("sail",), topic=("Projects & Aspirations", "Boat", "Sails"))]
