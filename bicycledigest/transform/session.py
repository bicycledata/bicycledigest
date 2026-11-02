import logging

import pandas as pd
import yaml
from analyze.analyze_session import *
from constants import CONFIG_PATH, REPOSITORY_PATH
from extract.sensor_files import *
from transform.event import *


class BicycleSession:
    """
    Class encapsulating the concept of a 'session' (1 ride).
    """

    def __init__(self, config=CONFIG_PATH, sources={"": ""}, output_dir="out", road_info=True) -> None:

        with open(config, encoding="utf-8", mode="r") as config_file:
            self.config = yaml.safe_load(config_file)

        # SOURCE FILES
        config_sources = self.config["sources"]
        self.button_file = os.path.join(REPOSITORY_PATH, config_sources["button_file"])
        self.lidar_file = os.path.join(REPOSITORY_PATH, config_sources["lidar_file"])
        self.gps_file = os.path.join(REPOSITORY_PATH, config_sources["gps_file"])
        self.radar_file = os.path.join(REPOSITORY_PATH, config_sources["radar_file"])
        if not "" in sources:
            self.button_file = os.path.join(REPOSITORY_PATH, sources["button_file"])
            self.lidar_file = os.path.join(REPOSITORY_PATH, sources["lidar_file"])
            self.gps_file = os.path.join(REPOSITORY_PATH, sources["gps_file"])
            self.radar_file = os.path.join(REPOSITORY_PATH, sources["radar_file"])

        # DETECTION PARAMETERS
        self.threshold = -1
        if self.config["eventType"]["oc"] and self.config["eventType"]["ot"]:
            self.threshold = self.config["eventType"]["threshold"]["value"]
        self.delta = self.config["detection"]["delta"]["value"]
        self.epsilon = self.config["detection"]["epsilon"]["value"]

        self.output_dir = output_dir

        self.button_df = read_button_file(self.button_file)
        try:
            self.gps_df = read_gps_file(self.gps_file)
        except Exception:
            logging.exception("Could not read GPS file %s; GPS fields will be empty.", self.gps_file)
            self.gps_df = empty_gps_df()
        self.lidar_df = read_lidar_file(self.lidar_file)
        self.radar_df = read_radar_file(self.radar_file)

        self.df_ot, self.df_oc = self.decide_otoc()

        self.events = []
        self.make_events()

        lonlatlist = self.construct_lonlat_list()
        roads = [empty_road_info() for _ in lonlatlist]
        if not road_info:  # sensor data only, do not pair events with road info
            logging.info("Skipping road info lookup; road fields will be empty.")
        elif any(lon != 0.0 and lat != 0.0 for lon, lat in lonlatlist):
            try:
                roads = get_road_info(lonlatlist, "drive")
            except Exception:
                logging.exception("Could not obtain road info; road fields will be empty.")
        else:
            logging.warning("No GPS positions for any event; GPS and road fields will be empty.")
        for i, e in enumerate(self.events):
            e.road_info = roads[i]

        self.df_events = self.events_to_csv()

    def construct_lonlat_list(self):
        """
        Return a list of [lon,lat] pairs one for each event.
        """
        logging.info("Constructing list of [lon,lat] pairs for all events.")

        lonlatlist = []
        for e in self.events:
            # [lon,lat] pairs, in that order!
            if len(e.gps_trace) > 0:
                lonlatlist.append([float(e.gps_trace[0][1]), float(e.gps_trace[0][0])])
            else:
                lonlatlist.append([0.0, 0.0])

        return lonlatlist

    def print_info(self) -> None:
        """
        Print summary info about the session.
        """
        print()
        print("-" * 20, "SESSION INFO", "-" * 20)
        print("button_file:", self.button_file)
        print("-" * 10)
        print("threshold:", self.threshold)
        print("-" * 10)
        print("dataframe OTs:\n", self.df_ot)
        print("-" * 10)
        print("dataframe OCs:\n", self.df_oc)
        print("-" * 10 + "\n")

    def make_events(self) -> None:
        """
        Create an event for each button press.

        TODO:
        - Extend to OCs as well.
        """
        logging.info("Making events.")

        ldf = self.lidar_df
        gpsdf = self.gps_df

        # get excerpts based on button presses
        for _, bp in self.df_ot.iterrows():
            ps = bp["press_start"]

            excerpt_start = ps - pd.to_timedelta("3s")  # 3 seconds look-back
            excerpt_end = ps + pd.to_timedelta("1s")

            edf_lidar = ldf.loc[(ldf["time"] > excerpt_start) & (ldf["time"] < excerpt_end)]  # excerpt df for lidar
            edf_gps = gpsdf.loc[
                (gpsdf["time"].dt.tz_localize(None) > excerpt_start.to_datetime64())
                & (gpsdf["time"].dt.tz_localize(None) < excerpt_end.to_datetime64())
            ]  # excerpt df for lidar
            e = Event(
                etype="ot",
                output_dir=self.output_dir,
                button_press=bp,
                lidar_excerpt=edf_lidar,
                gps_excerpt=edf_gps,
                delta=self.delta,
                epsilon=self.epsilon,
            )
            self.events.append(e)

    def decide_otoc(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """
        Return dataframes for OT presses and OC presses based on button press
        lengths.
        """

        logging.info("Classifying OTs and OCs from button presses.")

        OTs = self.button_df.loc[self.button_df["duration"] > self.threshold]
        OCs = self.button_df.loc[self.button_df["duration"] <= self.threshold]

        logging.info("Found %d OTs and %d OCs.", len(OTs), len(OCs))

        return OTs, OCs

    def events_to_csv(self) -> pd.DataFrame:
        """
        Load all session events to a dataframe and dump them in a CSV file.

        Return df.
        """
        events_filepath = os.path.join(REPOSITORY_PATH, self.output_dir, "events.csv")
        logging.info("Dumping events to CSV file.")

        hashes = []
        types = []
        times = []
        min_lds = []
        gps_lats = []
        gps_lons = []

        road_refs = []
        road_types = []
        road_maxspeeds = []
        road_oneways = []
        road_lanes = []
        road_lengths = []
        road_widths = []

        for e in self.events:
            hashes.append(e.hash)
            types.append(e.etype)
            try:
                # pd.Timestamp treats naive datetime64 as UTC (datetime.timestamp() would use local time)
                times.append(pd.Timestamp(e.t_list[0]).timestamp())
            except:
                print("No event found, using timestamp of button press.")
                times.append(pd.Timestamp(e.ps).timestamp())
            try:
                min_lds.append(min(e.ld_list))
            except:
                print("No event found, setting min_lds to NaN.")
                min_lds.append(float("nan"))
            if e.gps_trace and tuple(e.gps_trace[0]) != (0.0, 0.0):
                gps_lats.append(e.gps_trace[0][0])
                gps_lons.append(e.gps_trace[0][1])
            else:  # no GPS for this event, leave empty
                gps_lats.append(None)
                gps_lons.append(None)
            road_refs.append(e.road_info["ref"])
            road_types.append(e.road_info["type"])
            road_maxspeeds.append(e.road_info["maxspeed"])
            road_oneways.append(e.road_info["oneway"])
            road_lanes.append(e.road_info["numlanes"])
            road_lengths.append(e.road_info["length"])
            road_widths.append(e.road_info["width"])

        df_events = pd.DataFrame(
            {
                "hash": hashes,
                "type": types,
                "time": times,
                "latdist_min": min_lds,
                "gps_lat": gps_lats,
                "gps_lon": gps_lons,
                "road_ref": road_refs,
                "road_type": road_types,
                "road_maxspeed": road_maxspeeds,
                "road_oneway": road_oneways,
                "road_lanes": road_lanes,
                "road_length": road_lengths,
                "road_width": road_widths,
            }
        )

        # do not write the unnemaed index column to CSV
        df_events.to_csv(events_filepath, index=False)

        return df_events
