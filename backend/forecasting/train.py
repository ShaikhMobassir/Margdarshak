"""Train forecasting models with ``python -m backend.forecasting.train``."""

import sys

from .train_model import main


if __name__ == "__main__":
    main(sys.argv[1:])
