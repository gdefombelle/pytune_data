"""Faits déterministes du référentiel 2017, calculés hors ligne."""
import argparse
import json
from pathlib import Path
import re

from unidecode import unidecode


def _key(text):
    return " ".join(re.findall(r"[a-z0-9]+", unidecode(text).lower()))


_COUNTRIES = {
    "US": "US|U.S.|USA|United States|United States of America|Etats-Unis|Vereinigte Staaten",
    "UK": "UK|U.K.|Great Britain|England|United Kingdom|Angleterre|Vereinigtes Königreich|Großbritannien|Wales",
    "Scotland": "Scotland|Ecosse|Schottland",
    "Germany": "Germany|Deutschland|Allemagne",
    "France": "France|Frankreich",
    "Austria": "Austria|Österreich|Autriche",
    "Austria-Hungary": "Austria Hungary|Österreich Ungarn|Autriche Hongrie",
    "Canada": "Canada|Kanada",
    "Belgium": "Belgium|Belgien|Belgique",
    "Netherland": "Nederland|Netherlands|The Netherlands|Holland|Niederlande|Pays-Bas",
    "Switzerland": "Switzerland|Schweiz|Suisse",
    "Italy": "Italy|Italia|Italien|Italie",
    "Denmark": "Denmark|Danmark|Dänemark|Danemark",
    "Sweden": "Sweden|Schweden|Suède",
    "Norway": "Norway|Norwegen|Norvège",
    "Finland": "Finland|Finnland|Finlande",
    "Russia": "Russia|Russland|Russie",
    "Czech Republic": "Czech Republic|Czechia|Tschechien|République tchèque",
    "Bohemia": "Bohemia|Böhmen|Bohême",
    "Poland": "Poland|Polen|Pologne",
    "Spain": "Spain|España|Spanien|Espagne",
    "Australia": "Australia|Australien|Australie",
    "Japan": "Japan|Japon",
    "China": "China|Chine",
    "Korea": "Korea|Corée",
    "South Korea": "South Korea|Südkorea|Corée du Sud",
    "Brazil": "Brazil|Brasilien|Brésil",
}
COUNTRY = {_key(alias): country for country, aliases in _COUNTRIES.items() for alias in aliases.split("|")}

_STATES = {
    "AL": "Alabama|Ala", "AK": "Alaska", "AZ": "Arizona|Ariz", "AR": "Arkansas|Ark",
    "CA": "California|Calif|Cal", "CO": "Colorado|Colo", "CT": "Connecticut|Conn",
    "DE": "Delaware|Del", "FL": "Florida|Fla", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois|Ill", "IN": "Indiana|Ind",
    "IA": "Iowa", "KS": "Kansas|Kans", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts|Mass",
    "MI": "Michigan|Mich", "MN": "Minnesota|Minn", "MS": "Mississippi|Miss",
    "MO": "Missouri", "MT": "Montana|Mont", "NE": "Nebraska|Nebr",
    "NV": "Nevada|Nev", "NH": "New Hampshire|N H", "NJ": "New Jersey|N J",
    "NM": "New Mexico|N M", "NY": "New York|N Y", "NC": "North Carolina|N C",
    "ND": "North Dakota|N D", "OH": "Ohio", "OK": "Oklahoma|Okla",
    "OR": "Oregon|Ore", "PA": "Pennsylvania|Penna|Penn", "RI": "Rhode Island|R I",
    "SC": "South Carolina|S C", "SD": "South Dakota|S D", "TN": "Tennessee|Tenn",
    "TX": "Texas|Tex", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington|Wash", "WV": "West Virginia|W Va", "WI": "Wisconsin|Wis|Wisc",
    "WY": "Wyoming|Wyo", "DC": "District of Columbia|D C",
}
STATE = {_key(alias): state for state, aliases in _STATES.items()
         for alias in (state, *aliases.split("|"))}
_US_CITIES = {
    "New York": ("NY", "New York City|N Y City|NYC"),
    "Brooklyn": ("NY", ""), "Buffalo": ("NY", ""), "Rochester": ("NY", ""),
    "Albany": ("NY", ""), "Syracuse": ("NY", ""), "Utica": ("NY", ""),
    "Chicago": ("IL", ""), "Rockford": ("IL", ""), "Aurora": ("IL", ""),
    "Philadelphia": ("PA", "Phila|Philad|Philadelphie"),
    "Pittsburgh": ("PA", "Pittsburg"), "Scranton": ("PA", ""), "Reading": ("PA", ""),
    "Boston": ("MA", ""), "Worcester": ("MA", ""), "Cambridge": ("MA", ""),
    "Newark": ("NJ", ""), "Jersey City": ("NJ", ""), "Paterson": ("NJ", ""),
    "Baltimore": ("MD", ""), "Cincinnati": ("OH", ""), "Cleveland": ("OH", ""),
    "Columbus": ("OH", ""), "Dayton": ("OH", ""), "Detroit": ("MI", ""),
    "Grand Rapids": ("MI", ""), "Kalamazoo": ("MI", ""), "Milwaukee": ("WI", ""),
    "Indianapolis": ("IN", ""), "South Bend": ("IN", ""), "Elkhart": ("IN", ""),
    "St. Louis": ("MO", "Saint Louis"), "Kansas City": ("MO", ""),
    "Los Angeles": ("CA", ""), "San Francisco": ("CA", ""), "Oakland": ("CA", ""),
    "Seattle": ("WA", ""), "Providence": ("RI", ""), "New Haven": ("CT", ""),
    "Bridgeport": ("CT", ""), "Hartford": ("CT", ""), "Meriden": ("CT", ""),
    "Minneapolis": ("MN", ""), "St. Paul": ("MN", "Saint Paul"),
}
_CITIES = {
    "UK": "London/Londres|Liverpool|Manchester|Birmingham|Leeds|Sheffield|Bristol|Newcastle upon Tyne",
    "Scotland": "Edinburgh/Édimbourg|Glasgow|Dundee",
    "France": "Paris|Lyon|Marseille|Toulouse|Nantes|Bordeaux",
    "Germany": "Berlin|Leipzig/Leipsic|Hamburg/Hambourg|Dresden/Dresde|Stuttgart|Munich/München|"
               "Cologne/Köln|Frankfurt/Frankfort|Braunschweig/Brunswick|Düsseldorf|Barmen|"
               "Hanover/Hannover|Eisenberg|Nuremberg/Nürnberg|Gotha|Chemnitz|Augsburg|Weimar|Bayreuth",
    "Austria": "Vienna/Wien/Vienne|Salzburg|Graz",
    "Switzerland": "Zurich/Zürich|Geneva/Genève|Basel/Bâle|Bern/Berne",
    "Belgium": "Brussels/Bruxelles/Brussel|Antwerp/Anvers|Liège",
    "Netherland": "Amsterdam|Rotterdam|Utrecht|The Hague/Den Haag",
    "Italy": "Florence/Firenze|Rome/Roma|Milan/Milano|Turin/Torino|Naples/Napoli",
    "Czech Republic": "Prague/Praha|Hradec Králové",
    "Denmark": "Copenhagen/København", "Sweden": "Stockholm|Gothenburg/Göteborg",
    "Norway": "Oslo/Christiania/Kristiania|Bergen", "Finland": "Helsinki",
    "Russia": "Moscow/Moskva/Moscou|St. Petersburg/Saint Petersburg/Petrograd/Leningrad",
    "Poland": "Warsaw/Warszawa/Varsovie", "Spain": "Barcelona|Madrid",
    "Canada": "Toronto|Montreal/Montréal|Quebec City|Ottawa|Vancouver",
    "Australia": "Sydney|Melbourne|Brisbane|Adelaide",
    "Japan": "Tokyo/Tokio|Hamamatsu|Osaka|Nagoya|Yokohama",
    "China": "Shanghai|Beijing/Peking|Guangzhou/Canton", "South Korea": "Seoul/Séoul",
    "Brazil": "São Paulo|Rio de Janeiro",
}
CITY = {_key(alias): (names[0], country, None)
        for country, cities in _CITIES.items() for group in cities.split("|")
        for names in [group.split("/")] for alias in names}
CITY.update({_key(alias): (city, "US", state) for city, (state, aliases) in _US_CITIES.items()
             for alias in (city, *filter(None, aliases.split("|")))})


def country_name(value):
    return COUNTRY.get(_key(value))


def location(value):
    parts = [part.strip() for part in re.split(r"[,;]", value) if part.strip()]
    if not parts:
        return None, None
    head = _key(parts[0])
    if not head:
        return None, None
    explicit = country_name(parts[0])
    if explicit and len(parts) > 1:
        city = CITY.get(_key(parts[1]))
    elif parts[0][0].isdigit() and len(parts) > 1 and head.split()[0].isdigit():
        city = CITY.get(_key(parts[1]))
    else:
        city = CITY.get(head)
    if city:
        place, country, state = city
        following = parts[1:] if not explicit else parts[2:]
        other = country_name(following[0]) if following else None
        state_hint = STATE.get(_key(following[0])) if following and country == "US" else None
        if (explicit and explicit != country) or (other and other != country) or (state_hint and state_hint != state):
            return None, None
        return (f"{place}, {state}" if state else place), country
    if explicit:
        return None, explicit
    # Les codes courts ambigus ne valent pas une indication de pays à eux seuls.
    if head in STATE and (len(head.replace(" ", "")) > 2 or "." in parts[0]):
        return None, "US"
    return None, None


def years_active(founded, closed):
    if founded is not None:
        return f"{founded}–{closed if closed is not None else 'present'}"
    return f"–{closed}" if closed is not None else None


def extract(entries: Path, plan: Path, out: Path):
    with entries.open(encoding="utf-8") as stream:
        locations = {row["entry_id"]: location(raw) for row in map(json.loads, stream)
                     if (raw := row["location_raw"].strip())}
    data = json.loads(plan.read_text(encoding="utf-8"))
    facts = []
    for row in data["insert"] + data["update"]:
        places = set()
        countries = set()
        for ref in row["entry_ids"]:
            place, country = locations.get(ref, (None, None))
            if place:
                places.add(place)
            if country:
                countries.add(country)
        founded, closed = row["founded_year"], row["closed_year"]
        fields = dict(place=next(iter(places)) if len(places) == len(countries) == 1 else None,
                      country=next(iter(countries)) if len(countries) == 1 else None,
                      founded_year=founded, closed_year=closed, years_active=years_active(founded, closed),
                      permanently_closed=True if closed is not None else None)
        if founded is not None and closed is not None and closed < founded:
            fields.update(founded_year=None, closed_year=None, years_active=None, permanently_closed=None)
        fields = {field: value for field, value in fields.items() if value is not None}
        if fields:
            facts.append(dict(source_key=row["source_key"], fields=fields))
    out.mkdir(parents=True, exist_ok=True)
    (out / "ref_2017_facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = dict(locations_non_vides=len(locations), villes=sum(bool(p) for p, _ in locations.values()),
                  pays=sum(bool(c) for _, c in locations.values()),
                  lieux_rejetes=sum(not p and not c for p, c in locations.values()), fabricants=len(facts))
    (out / "ref_facts_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("entries", "plan", "out"):
        cli.add_argument(f"--{arg}", type=Path, required=True)
    print(json.dumps(extract(**vars(cli.parse_args()))))
