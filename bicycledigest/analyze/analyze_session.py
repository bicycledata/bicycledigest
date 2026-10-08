import logging
import os
import signal
import threading
import time

import osmnx as ox
from osmnx._errors import ResponseStatusCodeError
import overpy
import pandas as pd
from constants import *
from shapely.geometry import MultiPoint, Polygon
from transform import event

# def read_events_file(filename: str) -> pd.DataFrame:
#     """
#     Load events from the 'events.csv' and return the dataframe.
#     """
#
#     events_df = pd.read_csv(filename)
#     return events_df
#
#
# def construct_latlon_list(events_df: pd.DataFrame) -> list:
#     """
#     Take DF with two columns: lat,lon; and return a zipped list of these:
#         [[lat0,lon0], [lat1,lon1], [lat2,lon2],...]
#     """
#
#     latlon_list = events_df[["gps_lon", "gps_lat"]].values.tolist()
#     return latlon_list


# buffer around the GPS points when downloading the road network, in degrees (~50 m)
GPS_BUFFER_DEG = 0.0005
# radius of the per-event road network, used if the network for the whole ride can't be downloaded
EVENT_RADIUS_M = 50
# time limit for a single road network download, in seconds
DOWNLOAD_TIMEOUT_S = 180


def convex_hull_vertices(list_of_gps_pairs: list) -> Polygon:
    """
    From a list of [lon,lat] pairs, construct the convex hull of the points,
    padded by GPS_BUFFER_DEG. Works also for 1 or 2 (or collinear) points.
    """

    logging.info("Constructing the convex hull of the gps points.")

    # exclude vertices which are [0.0, 0.0] due to missing GPS
    reduced_gps_pairs = [(x, y) for x, y in list_of_gps_pairs if x != 0.0 and y != 0.0]

    return MultiPoint(reduced_gps_pairs).convex_hull.buffer(GPS_BUFFER_DEG)


def empty_road_info() -> dict:
    """
    Road info for an event without GPS; fields stay empty in the output.
    """

    return {
        "ref": None,
        "type": None,
        "maxspeed": None,
        "oneway": None,
        "numlanes": None,
        "length": None,
        "width": None,
    }


def road_info_from_graph(graph, lon: float, lat: float) -> dict:
    """
    Return info about the road (graph edge) nearest to (lon,lat).
    """

    # Find the nearest edge (road segment)
    u, v, key = ox.distance.nearest_edges(graph, X=lon, Y=lat)

    # Access the data dictionary for that specific road segment
    edge_data = graph.get_edge_data(u, v, key) or {}

    return {
        "ref": edge_data.get("ref", 0),
        "type": edge_data.get("highway", ""),
        "maxspeed": edge_data.get("maxspeed", 0),
        "oneway": edge_data.get("oneway", False),
        "numlanes": edge_data.get("lanes", 0),
        "length": edge_data.get("length"),
        "width": edge_data.get("width", []),
    }


def _is_no_data_error(err: Exception) -> bool:
    """
    True if osmnx failed because there are no roads in the requested area (as
    opposed to a network/server problem).
    """

    return isinstance(err, ValueError) and not isinstance(err, ResponseStatusCodeError)


def _timeout_handler(signum, frame):
    raise TimeoutError(f"Road network download took longer than {DOWNLOAD_TIMEOUT_S} s.")


def download_graph(download, *args, **kwargs):
    """
    Call an osmnx graph download function with a time limit of DOWNLOAD_TIMEOUT_S.

    osmnx retries 429/504 responses from Overpass indefinitely, which would hang
    the whole processing; this turns that into a TimeoutError instead.
    """

    if threading.current_thread() is not threading.main_thread():  # signals only work in the main thread
        return download(*args, **kwargs)

    previous_handler = signal.signal(signal.SIGALRM, _timeout_handler)
    signal.alarm(DOWNLOAD_TIMEOUT_S)
    try:
        return download(*args, **kwargs)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous_handler)


def get_road_info(list_of_gps_pairs: list, net_type: str) -> list:
    """
    Get road info from [lon,lat] coordinates. Find closest "edge" and return its
    properties, one dict per pair. Failures are logged and the affected events
    get empty road info.

    net_type    :   what road network to focus on; default is "drive"
    """

    logging.info("Obtaining road information for each event.")

    roads = [empty_road_info() for _ in list_of_gps_pairs]

    # Download the road network for the whole ride at once
    graph = None
    try:
        gps_polygon = convex_hull_vertices(list_of_gps_pairs)
        logging.info("Caching map information for the polygon.")
        graph = download_graph(ox.graph_from_polygon, gps_polygon, network_type=net_type)
    except Exception as err:
        if _is_no_data_error(err):
            # per-event areas lie within the ride's area, so they would have no roads either
            logging.warning("No roads found around the ride (%s); road fields will be empty.", err)
            return roads
        logging.exception("Could not get road network for the ride; falling back to per-event lookups.")

    for i, (lon, lat) in enumerate(list_of_gps_pairs):

        if lon == 0.0 and lat == 0.0:
            # case when there was no good gps around event time
            continue

        try:
            if graph is not None:
                roads[i] = road_info_from_graph(graph, lon, lat)
            else:
                event_graph = download_graph(
                    ox.graph_from_point, (lat, lon), dist=EVENT_RADIUS_M, network_type=net_type
                )
                roads[i] = road_info_from_graph(event_graph, lon, lat)
        except Exception as err:
            if _is_no_data_error(err):
                logging.warning("No road near [lon,lat] = [%s, %s]; road fields will be empty.", lon, lat)
                continue
            logging.exception("Could not get road info for [lon,lat] = [%s, %s]; road fields will be empty.", lon, lat)
            if graph is None:  # the map server is failing; don't keep trying for the remaining events
                logging.error("Skipping road info for the remaining events.")
                break

    return roads


# ---------- get road info with Overpy ------------
# basically doesn't work;
# def get_road_info(tolerance: int, gps_lat: float, gps_lon: float) -> dict:
#     """
#     Find (snap-to-road) the closest road to the (gps_lat,gps_lon) coordinates.
#     Plus/minus 10m, otherwise return empty JSON.
#
#     tolerance:
#     """
#     api = overpy.Overpass()
#     r = api.query(f'way(around:{tolerance},{gps_lat},{gps_lon})["highway"];out;')
#     print("Sleeping 0.25s.", flush=True)
#     time.sleep(0.5)
#
#     road_info = {}
#     try:
#         road_info = r.ways[0]
#     except:
#         print("Could not retrieve road information.", flush=True)
#
#     return road_info

# return [r.ways[x].tags for x in range(len(r.ways))]
