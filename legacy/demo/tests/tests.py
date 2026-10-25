import os
# import unittest

from unittest import TestCase


TEST_DIR = os.path.dirname(__file__)
DATA_DIR = os.path.join(TEST_DIR, 'data')


class MyTest(TestCase):

    def test_1(self):
        pass
