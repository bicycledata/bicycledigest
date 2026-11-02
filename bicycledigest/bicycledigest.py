#!/usr/bin/python3
"""
bicycledigest.py

Package for processing data collected with the bicycle logger.
"""

import argparse
import logging
import os

import matplotlib.pyplot as plt
import pandas as pd
import yaml
from constants import CONFIG_PATH
from transform.event import *
from transform.session import BicycleSession

logger = logging.getLogger(__name__)
stream_handler = logging.StreamHandler()
stream_handler.setLevel(logging.INFO)
file_handler = logging.FileHandler("digest.log")
file_handler.setLevel(logging.DEBUG)

logging.basicConfig(
    format="%(asctime)s.%(msecs)03d %(levelname)s %(message)s",
    encoding="utf-8",
    level=logging.DEBUG,
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[stream_handler, file_handler],  # logging to console as well
)


def tracking_density(s: BicycleSession) -> None:
    """
    CURRENTLY NOT USED.

    Experimental scoring of each latdist reading based on proximity of other
    readings to it.
    """

    for _, e in enumerate(s.events):
        eps = pd.Timedelta(milliseconds=150)
        delta = 40
        running_score = []
        print(len(e.distance))
        for i in range(len(e.distance)):
            score = 0
            window = e.loc[(e["time"] > e.time.iloc[i] - eps) & (e["time"] < e.time.iloc[i] + eps)]
            print("latdist_i =", e.distance.iloc[i])
            print(window)
            score = sum([1 if abs(x - e.distance.iloc[i]) < delta else 0 for x in window["distance"]])
            running_score.append(score)

        plt.scatter(range(len(running_score)), running_score)
        plt.show()


def process_folder(data_dir: str, road_info: bool = True) -> None:
    """
    Run the digest on each subfolder of data_dir. Each subfolder is expected to
    contain bicyclebutton, bicyclegps, bicyclelidar and bicycleradar; output goes to an
    "out" folder inside that subfolder.
    """

    data_dir = os.path.abspath(data_dir)
    for name in sorted(os.listdir(data_dir)):
        subdir = os.path.join(data_dir, name)
        if not os.path.isdir(subdir):
            continue

        source_files = {
            "button_file": os.path.join(subdir, "bicyclebutton"),
            "gps_file": os.path.join(subdir, "bicyclegps"),
            "lidar_file": os.path.join(subdir, "bicyclelidar"),
            "radar_file": os.path.join(subdir, "bicycleradar"),
        }
        # GPS is optional: without it the GPS fields are left empty
        missing = [f for k, f in source_files.items() if k != "gps_file" and not os.path.isfile(f)]
        if missing:
            logger.warning("Skipping %s, missing files: %s", subdir, ", ".join(missing))
            continue

        output_dir = os.path.join(subdir, "out")
        os.makedirs(output_dir, exist_ok=True)
        logger.info("Processing %s", subdir)
        try:
            s = BicycleSession(sources=source_files, output_dir=output_dir, road_info=road_info)
            s.print_info()
        except Exception:
            logger.exception("Failed to process %s", subdir)


def main() -> None:

    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--OutputDir", help="Path to the output directory.", default="out")
    parser.add_argument("-b", "--ButtonFile", help="Path of the button file relative to repository dir.")
    parser.add_argument("-g", "--GPSFile", help="Path of the GPS file relative to repository dir.")
    parser.add_argument("-l", "--LidarFile", help="Path of the lidar file relative to repository dir.")
    parser.add_argument("-r", "--RadarFile", help="Path of the radar file relative to repository dir.")
    parser.add_argument(
        "-d",
        "--DataDir",
        help="Path to a folder whose subfolders each contain bicyclebutton, bicyclegps, bicyclelidar and bicycleradar. Output of each subfolder goes to its 'out' folder.",
    )
    parser.add_argument(
        "-n",
        "--NoRoadInfo",
        action="store_true",
        help="Only process the sensor files; do not look up road info for the events. Same as 'roadInfo: false' in config.",
    )
    args = parser.parse_args()

    with open(CONFIG_PATH, encoding="utf-8", mode="r") as config_file:
        config = yaml.safe_load(config_file)
    road_info = config.get("roadInfo", True) and not args.NoRoadInfo

    if args.DataDir:
        process_folder(args.DataDir, road_info)
        return

    if args.ButtonFile and args.GPSFile and args.LidarFile and args.RadarFile:  # either all files passed in commandline
        source_files = {
            "button_file": args.ButtonFile,
            "gps_file": args.GPSFile,
            "lidar_file": args.LidarFile,
            "radar_file": args.RadarFile,
        }
        s = BicycleSession(sources=source_files, output_dir=args.OutputDir, road_info=road_info)
    else:  # or all files come from config
        data_dir = config["sources"].get("folder")
        if data_dir:  # same as passing --DataDir
            process_folder(data_dir, road_info)
            return
        s = BicycleSession(output_dir=args.OutputDir, road_info=road_info)

    s.print_info()

    # plt.clf()
    # for _, event in enumerate(s.events):
    #
    #     plt.ylim(0, 500)
    #     plt.plot(event.ld_list)
    #
    # plt.savefig(os.path.join("out", "all_ots.png"))


if __name__ == "__main__":

    main()
