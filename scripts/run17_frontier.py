"""Re-use the reference transaction driver for the CP18 continuation."""
import argparse

import run16_frontier as driver

RUN, CP = "RUN-0017", "CP-0019"
TEMP = driver.TEMP
STATE = TEMP / "runs" / f"{RUN}.json"


def query(key, *args, **kwargs):
    return driver.request(key, *args, run_id=RUN, checkpoint=CP, **kwargs)


def execute(mode, start):
    # These settings are local to the command process. RUN-0016 remains replayable
    # through its own entry point with its original identities and paths.
    driver.RUN, driver.CP, driver.STATE = RUN, CP, STATE
    driver.REPORTS = TEMP / "reports" / f"{RUN}-batches"
    driver.PLANS = TEMP / "reports" / f"{RUN}-identities"
    driver.TRANSACTIONS = TEMP / "reports" / f"{RUN}-canonical"
    driver.IDENTITIES = "Q-RUN17-ID-"
    driver.Canonical.checkpoint = CP
    driver.Canonical.id_prefix = "R17"
    driver.Canonical.metadata_prefixes = (*driver.Canonical.metadata_prefixes, driver.IDENTITIES)
    focal = {
        0: "prokop", 128: "gray", 256: "clark", 384: "pfeffer",
        512: "schaafsma", 640: "merchant", 768: "foster", 896: "brandt",
        1024: "graham", 1152: "minderer", 1280: "zehr", 1408: "sclar",
        1536: "neriec", 1664: "lee", 1792: "dill", 1920: "smith-flow",
        2048: "xiao", 2176: "kohn", 2304: "muller-waves", 2432: "chan-haltere",
        2560: "burdohan", 2688: "maurange", 2816: "gilmore", 2944: "ichikawa",
        3072: "pratt", 3200: "cooper-nav", 3328: "tsai-walk", 3456: "triphan",
        3584: "warrant-nocturnal", 3712: "wylie-flow", 3840: "kaminiarz", 3968: "ibbotson",
        4096: "moller-landmark", 4224: "currier-orient", 4352: "ekeberg-swim", 4480: "helmbrecht",
        4608: "bender-saccade", 4736: "gebehart-reflex",
        4864: "wolf-turn", 4992: "burr-flow",
        5120: "lindner-motion", 5248: "thibos-grating",
        5376: "hol-motion", 5504: "kathman-haltere",
        5632: "apps-locomotion", 5760: "harischandra-feedback",
        5888: "jalaleddini-fusimotor", 6016: "ogihara-quail",
        6144: "ding-song", 6272: "webb-robots",
        6400: "takemura-motion", 6528: "weber-wing",
        6656: "chapman-migration", 6784: "meng-flow",
        6912: "barraza-flow", 7040: "krauzlis-pursuit",
        7168: "collett-compass",
    }.get(start)
    version = {
        0: "01", 256: "02", 512: "03", 768: "04",
        1024: "05", 1280: "06", 1536: "07", 1792: "08", 2048: "09", 2304: "10", 2560: "11", 2816: "12", 3072: "13", 3328: "14", 3584: "15", 3840: "16", 4096: "17", 4352: "18", 4608: "19",
        4864: "20",
        5120: "21",
        5376: "22",
        5632: "23",
        5888: "24",
        6144: "25",
        6400: "26",
        6656: "27",
        6912: "28",
        7168: "29",
    }.get(start)
    driver.execute(mode, start, focal_name=focal, version_round=version)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("source", "plan", "hydrate", "register"))
    parser.add_argument("start", type=int)
    args = parser.parse_args()
    execute(args.mode, args.start)
