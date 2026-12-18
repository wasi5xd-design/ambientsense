"""Routes every Sample to the enabled event detectors."""
from .a1_approach import ApproachDetector
from .b1_knock import KnockDetector
from .c5_light_left_on import LightLeftOnDetector

DETECTORS = {"A1": ApproachDetector, "B1": KnockDetector, "C5": LightLeftOnDetector}


class DetectionEngine:
    def __init__(self, cfg):
        self.detectors = [cls(cfg) for name, cls in DETECTORS.items()
                          if cfg["events"][name]["enabled"]]

    def process(self, sample):
        """Return the list of DetectedEvent decided after this sample."""
        out = []
        for d in self.detectors:
            out += d.process(sample)
        return out

    @property
    def rejections(self):
        return [r for d in self.detectors for r in d.rejections]
