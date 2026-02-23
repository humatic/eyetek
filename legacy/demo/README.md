# Eyetek Demo Package

A Qt-powered user interface for demoing the core Eyetek functionality.


## Install

Prerequisites:

    sudo apt install python3 python3-pip python3-venv

Configure a Python virtual environment at the root of the project:

    python3 -m venv .venv

Enable the virtual environment:

    source .venv/bin/activate

Upgrade `pip` before installing any dependencies:

    pip install -U pip

Install all development dependencies:

    pip install -r requirements.txt

Build the project into a Python wheel and install:

    python -m build
    pip install dist/*.whl

Alternatively, install the Python package in development mode:

    pip install -e .

Run unit suite:

    python -m unittest
