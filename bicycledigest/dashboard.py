import argparse
import logging

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.express as px
import yaml
from constants import *
from dash import Dash, Input, Output, callback, dcc, html


def load_events(data_dir: str) -> pd.DataFrame:
    """
    Read events.csv from the "out" folder of each subfolder of data_dir (as
    produced by the digest in folder mode) and combine them. The subfolder name is
    kept in the "session" column.
    """

    data_dir = os.path.abspath(data_dir)
    frames = []
    for name in sorted(os.listdir(data_dir)):
        events_file = os.path.join(data_dir, name, "out", "events.csv")
        if not os.path.isfile(events_file):
            continue
        try:
            frames.append(pd.read_csv(events_file).assign(session=name))
        except Exception:
            logging.exception("Could not read %s, skipping it.", events_file)

    if not frames:
        raise SystemExit(f"No events.csv found in the 'out' folder of any subfolder of {data_dir}.")

    return pd.concat(frames, ignore_index=True)


parser = argparse.ArgumentParser()
parser.add_argument(
    "-d",
    "--DataDir",
    help="Folder whose subfolders each contain out/events.csv. Defaults to 'folder' in config.yml; if that is empty too, out/events.csv in the repository is used.",
)
args = parser.parse_args()

data_dir = args.DataDir
if not data_dir:
    with open(CONFIG_PATH, encoding="utf-8", mode="r") as config_file:
        data_dir = yaml.safe_load(config_file)["sources"].get("folder")

if data_dir:
    df = load_events(data_dir)
else:
    df = pd.read_csv(os.path.join(REPOSITORY_PATH, "out", "events.csv")).assign(session="out")

app = Dash(__name__, external_stylesheets=[dbc.themes.BOOTSTRAP])

# Requires Dash 2.17.0 or later
app.layout = dbc.Container(
    [
        dbc.Row(
            [
                html.H1(children="Session information", style={"textAlign": "center"}),
                dbc.Col(dcc.Dropdown(df.type.unique(), "ot", id="dropdown-selection")),
                dbc.Col(
                    dcc.Dropdown(
                        sorted(df.session.unique()),
                        [],
                        id="session-selection",
                        multi=True,
                        placeholder="All sessions",
                    )
                ),
            ],
            className="h-10",
        ),
        dbc.Row(
            [
                dcc.Graph(id="map-lidar"),
            ],
            className="h-75",
        ),
        dbc.Row(
            [
                dbc.Col(dcc.Graph(id="histogram-lidar")),
                dbc.Col(html.H2(children="Placeholder", style={"textAlign": "center"})),
            ],
            className="h-15",
        ),
    ],
    style={"height": "100vh"},
)


def filter_events(event_type: str, sessions: list) -> pd.DataFrame:
    """
    Return the events of the selected type from the selected sessions (all
    sessions if none are selected).
    """

    dff = df[df.type == event_type]
    if sessions:
        dff = dff[dff.session.isin(sessions)]

    return dff.reset_index()  # to have index accessible as a normal column


@callback(
    Output("map-lidar", "figure"),
    Input("dropdown-selection", "value"),
    Input("session-selection", "value"),
)
def update_lidar_map(event_type, sessions):
    dff = filter_events(event_type, sessions)

    # use x="index" if you want just enumerated ladtists plotted
    fig = px.scatter_map(
        dff,
        lat="gps_lat",
        lon="gps_lon",
        color="latdist_min",
        size="latdist_min",
        color_continuous_scale="solar",
        size_max=10,
        zoom=12,
        hover_name="hash",
        hover_data=["session", "road_ref", "road_lanes", "road_maxspeed", "road_width", "road_oneway"],
        title="Overtakes",
    )

    return fig


@callback(
    Output("histogram-lidar", "figure"),
    Input("dropdown-selection", "value"),
    Input("session-selection", "value"),
)
def update_lidar_histogram(event_type, sessions):
    dff = filter_events(event_type, sessions)

    # use x="index" if you want just enumerated ladtists plotted
    fig = px.histogram(dff, x="latdist_min", title="Lateral distances")

    return fig


if __name__ == "__main__":
    app.run(debug=True)
