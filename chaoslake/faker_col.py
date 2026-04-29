"""Faker-backed generators — numpy-vectorised for performance."""

from __future__ import annotations

import numpy as np
import polars as pl

from chaoslake.base import BaseColumnGenerator

# ── Pre-baked name pools ──────────────────────────────────────────────────────

_FIRST_NAMES = np.array([
    "James", "Mary", "John", "Patricia", "Robert", "Jennifer", "Michael", "Linda",
    "William", "Barbara", "David", "Elizabeth", "Richard", "Susan", "Joseph", "Jessica",
    "Thomas", "Sarah", "Charles", "Karen", "Christopher", "Lisa", "Daniel", "Nancy",
    "Matthew", "Betty", "Anthony", "Margaret", "Mark", "Sandra", "Donald", "Ashley",
    "Steven", "Dorothy", "Paul", "Kimberly", "Andrew", "Emily", "Joshua", "Donna",
    "Kenneth", "Michelle", "Kevin", "Carol", "Brian", "Amanda", "George", "Melissa",
    "Timothy", "Deborah", "Ronald", "Stephanie", "Edward", "Rebecca", "Jason", "Sharon",
    "Jeffrey", "Laura", "Ryan", "Cynthia", "Jacob", "Kathleen", "Gary", "Amy",
    "Nicholas", "Angela", "Eric", "Shirley", "Jonathan", "Anna", "Stephen", "Brenda",
    "Larry", "Pamela", "Justin", "Emma", "Scott", "Nicole", "Brandon", "Helen",
    "Benjamin", "Samantha", "Raymond", "Katherine", "Gregory", "Debra", "Frank",
    "Rachel", "Alexander", "Carolyn", "Patrick", "Janet", "Jack", "Catherine",
    "Dennis", "Maria", "Jerry", "Heather", "Tyler", "Diane", "Aaron", "Julie",
    "Jose", "Joyce", "Adam", "Victoria", "Nathan", "Kelly", "Henry", "Christina",
    "Douglas", "Joan", "Zachary", "Evelyn", "Peter", "Lauren", "Kyle", "Judith",
    "Walter", "Olivia", "Ethan", "Frances", "Jeremy", "Martha", "Harold", "Cheryl",
    "Keith", "Megan", "Roger", "Andrea", "Gerald", "Ann", "Carl", "Alice",
    "Noah", "Hannah", "Lawrence", "Teresa", "Jesse", "Sara", "Joe", "Janice",
], dtype=object)

_LAST_NAMES = np.array([
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis",
    "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson",
    "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee", "Perez", "Thompson",
    "White", "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson", "Walker",
    "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill", "Flores",
    "Green", "Adams", "Nelson", "Baker", "Hall", "Rivera", "Campbell", "Mitchell",
    "Carter", "Roberts", "Turner", "Phillips", "Evans", "Collins", "Edwards", "Stewart",
    "Morris", "Murphy", "Cook", "Rogers", "Morgan", "Peterson", "Cooper", "Reed",
    "Bailey", "Bell", "Gomez", "Kelly", "Howard", "Ward", "Cox", "Diaz",
    "Richardson", "Wood", "Watson", "Brooks", "Bennett", "Gray", "James", "Reyes",
    "Cruz", "Hughes", "Price", "Myers", "Long", "Foster", "Sanders", "Ross",
    "Morales", "Powell", "Sullivan", "Russell", "Ortiz", "Jenkins", "Gutierrez",
    "Perry", "Butler", "Barnes", "Fisher", "Henderson", "Coleman", "Simmons",
    "Patterson", "Jordan", "Reynolds", "Hamilton", "Graham", "Kim", "Wallace",
    "Griffin", "West", "Cole", "Hayes", "Chavez", "Gibson", "Bryant", "Ellis",
    "Stevens", "Murray", "Ford", "Marshall", "Owens", "McDonald", "Harrison",
    "Ruiz", "Kennedy", "Webb", "Black", "Burke", "Barker", "Harmon", "Bradley",
], dtype=object)

_EMAIL_DOMAINS = np.array([
    "gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com",
    "protonmail.com", "aol.com", "mail.com", "zoho.com", "fastmail.com",
    "live.com", "me.com", "inbox.com",
], dtype=object)


def _generate_names(rng: np.random.Generator, row_count: int, unique: bool) -> list[str]:
    """Generate full names via numpy sampling."""
    fi = rng.integers(0, len(_FIRST_NAMES), size=row_count)
    li = rng.integers(0, len(_LAST_NAMES), size=row_count)
    if unique:
        names = [f"{_FIRST_NAMES[f]} {_LAST_NAMES[l]}" + (f" {i}" if i > 0 else "")
                 for i, (f, l) in enumerate(zip(fi, li))]
    else:
        names = [f"{_FIRST_NAMES[f]} {_LAST_NAMES[l]}" for f, l in zip(fi, li)]
    return names


def _generate_emails(rng: np.random.Generator, row_count: int, unique: bool) -> list[str]:
    """Generate email addresses via numpy sampling."""
    fi = rng.integers(0, len(_FIRST_NAMES), size=row_count)
    li = rng.integers(0, len(_LAST_NAMES), size=row_count)
    di = rng.integers(0, len(_EMAIL_DOMAINS), size=row_count)
    if unique:
        emails = [
            f"{_FIRST_NAMES[f].lower()}.{_LAST_NAMES[l].lower()}{i}@{_EMAIL_DOMAINS[d]}"
            for i, (f, l, d) in enumerate(zip(fi, li, di))
        ]
    else:
        emails = [
            f"{_FIRST_NAMES[f].lower()}.{_LAST_NAMES[l].lower()}@{_EMAIL_DOMAINS[d]}"
            for f, l, d in zip(fi, li, di)
        ]
    return emails


class FakerColumnGenerator(BaseColumnGenerator):
    """Generate string values from pre-baked numpy name/email pools."""

    def generate(self, row_count: int) -> pl.Series:
        if self.column.type == "name":
            values = _generate_names(self.rng, row_count, self.column.unique)
        elif self.column.type == "email":
            values = _generate_emails(self.rng, row_count, self.column.unique)
        else:
            raise ValueError(f"Unsupported FakerColumnGenerator type '{self.column.type}'")
        return pl.Series(self.column.name, values)
