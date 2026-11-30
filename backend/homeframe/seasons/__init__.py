"""Seasonal movie rows on the TVs: "For Halloween", "Christmas movies".

    calendar.py  when each season is on: fixed dates (wrapping the new year),
                 Easter, or the nth weekday of a month, each a window around it
    model.py     a season's shape, the built-in seasons, and checking an edit
    matching.py  which library titles belong to a season, and the day's row
    plex.py      the Plex library, read once a day (titles, genres, labels,
                 collections, watched) and posters for the TVs
    requests.py  with Overseerr/Seerr set up: a season's suggested classics not
                 in Plex as tiles to request, and the TVs' Coming soon
    service.py   the store (seasons, the Plex address, its token in the secret
                 store), the cached library and the rows the TVs are sent

A season's row is on a TV only while its window is open and the library has at
least a few titles for it; the rest of the year nothing shows.
"""
