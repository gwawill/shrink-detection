"""Where the generator's cities are on a map (T51, T53).

Kept in its own small module, with no heavy imports, so both the data generator and the API can
use it: the generator gives each warehouse its city's location, and the map falls back to it
when a warehouse's location has not been published yet.
"""

# (latitude, longitude) of each city centre. Close enough: the map shows one dot per warehouse.
CITY_COORDINATES = {
    "Memphis": (35.1495, -90.0490),
    "Indianapolis": (39.7684, -86.1581),
    "Reno": (39.5296, -119.8138),
    "Allentown": (40.6084, -75.4902),
    "Dallas": (32.7767, -96.7970),
    "Atlanta": (33.7490, -84.3880),
    "Columbus": (39.9612, -82.9988),
    "Phoenix": (33.4484, -112.0740),
}
