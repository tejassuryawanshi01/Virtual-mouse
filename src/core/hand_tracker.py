# Modules
import cv2
import mediapipe as mp
import math
try:
    import config
except ImportError:
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import config

# HandOperations / HandTracker class
class HandOperations():

    def __init__(self, mode=False, max_hands=2, detectConf=0.5, trackConf=0.5, modelComplexity=None):
        self.mode = mode
        self.max_hands = max_hands
        self.detectConf = float(detectConf)
        self.trackConf = float(trackConf)
        if modelComplexity is None:
            self.modelComplexity = getattr(config, 'MODEL_COMPLEXITY', 0)
        else:
            self.modelComplexity = int(modelComplexity)

        # Hand Object
        self.mpHands = mp.solutions.hands
        self.hands = self.mpHands.Hands(
            static_image_mode=self.mode,
            max_num_hands=self.max_hands,
            model_complexity=self.modelComplexity,
            min_detection_confidence=self.detectConf,
            min_tracking_confidence=self.trackConf
        )
        # Drawing Utility Object
        self.mpDraw = mp.solutions.drawing_utils

        # Specs for landmarks and connection lines
        self.lmSpec = self.mpDraw.DrawingSpec(color=(255, 255, 255), thickness=1, circle_radius=1) # White
        self.conSpec = self.mpDraw.DrawingSpec(color=(0, 255, 255), thickness=2) # Yellow lines
        self.lmList = []
        self.results = None

    # Function findHands: detects hands and draws landmarks & connection lines
    def findHands(self, frame, draw=True, bgImage=None):
        # Convert frame from BGR to RGB
        frameRGB = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        # Mark as not writeable to optimize MediaPipe processing speed
        frameRGB.flags.writeable = False

        # Process frame
        self.results = self.hands.process(frameRGB)

        out_frame = frame if bgImage is None else bgImage

        # Extract landmarks and draw for multiple hands
        if self.results and self.results.multi_hand_landmarks:
            for hlmarks in self.results.multi_hand_landmarks:
                if draw:
                    self.mpDraw.draw_landmarks(
                        out_frame,
                        hlmarks, 
                        self.mpHands.HAND_CONNECTIONS,
                        landmark_drawing_spec=self.lmSpec,
                        connection_drawing_spec=self.conSpec
                    )
        return out_frame

    # Function findPosition: Finds position of all 21 landmarks and stores in a list
    def findPosition(self, frame, numHands=0, draw=True):
        x = []
        y = []
        bbox = []
        self.lmList = []

        if self.results and self.results.multi_hand_landmarks:
            if numHands < len(self.results.multi_hand_landmarks):
                myHand = self.results.multi_hand_landmarks[numHands]
                frame_h, frame_w = frame.shape[:2]

                for id, lmark in enumerate(myHand.landmark):
                    cx, cy = int(lmark.x * frame_w), int(lmark.y * frame_h)
                    x.append(cx)
                    y.append(cy)
                    self.lmList.append([id, cx, cy])

                    if draw:
                        cv2.circle(frame, (cx, cy), 3, (0, 255, 255), 2)

                if x and y:
                    xmin, xmax = min(x), max(x)
                    ymin, ymax = min(y), max(y)
                    bbox = [xmin, ymin, xmax, ymax]

                    if draw:
                        boxLen = 20
                        cv2.rectangle(frame, (xmin - boxLen, ymin - boxLen), (xmax + boxLen, ymax + boxLen), (0, 0, 255), 2)
        
        return self.lmList, bbox

    # Function fingersUp: checks which tip landmarks are extended and returns a 5-element list
    def fingersUp(self):
        self.tipLmarks = [4, 8, 12, 16, 20]
        upList = []

        if not self.lmList or len(self.lmList) < 21:
            return upList

        # Dual-hand invariant thumb detection:
        # Check relative horizontal position of Index MCP (5) vs Pinky MCP (17)
        # If Index MCP is to the left of Pinky MCP, the thumb is on the left side of the hand.
        if self.lmList[5][1] < self.lmList[17][1]:
            # Thumb extended if tip (4) is to the left of IP joint (3)
            if self.lmList[self.tipLmarks[0]][1] < self.lmList[self.tipLmarks[0] - 1][1]:
                upList.append(1)
            else:
                upList.append(0)
        else:
            # Thumb extended if tip (4) is to the right of IP joint (3)
            if self.lmList[self.tipLmarks[0]][1] > self.lmList[self.tipLmarks[0] - 1][1]:
                upList.append(1)
            else:
                upList.append(0)

        # For Other 4 Fingers (Index, Middle, Ring, Pinky)
        # In image coordinates, y=0 is top. Finger is extended upwards if tip y < PIP y.
        for idx in range(1, 5):
            if self.lmList[self.tipLmarks[idx]][2] < self.lmList[self.tipLmarks[idx] - 2][2]:
                upList.append(1)
            else:
                upList.append(0)
        
        return upList

    # Function findDistance: calculates Euclidean distance between 2 landmarks
    def findDistance(self, p1, p2, frame, draw=True, radius=5, thkns=3):
        if not self.lmList or len(self.lmList) <= max(p1, p2):
            return None, frame, []
        
        x1, y1 = self.lmList[p1][1:]
        x2, y2 = self.lmList[p2][1:]
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        dist = math.hypot(x2 - x1, y2 - y1)
        
        if draw:
            cv2.line(frame, (x1, y1), (x2, y2), (0, 0, 255), thkns)
            cv2.circle(frame, (x1, y1), radius, (255, 0, 255), cv2.FILLED)
            cv2.circle(frame, (x2, y2), radius, (255, 0, 255), cv2.FILLED)
            cv2.circle(frame, (cx, cy), radius, (255, 255, 255), cv2.FILLED)

        return dist, frame, [x1, y1, x2, y2, cx, cy]

    def close(self):
        """Release MediaPipe resources."""
        if hasattr(self, 'hands') and self.hands:
            self.hands.close()

# Main Function for standalone test
def main():
    from platform_adapter.camera import create_camera_adapter, is_valid_frame
    cam_adapter = create_camera_adapter()
    init_res = cam_adapter.open_camera(
        preferred_index=getattr(config, "CAM_ID", 0),
        width=getattr(config, "PREF_WIN_W", 640),
        height=getattr(config, "PREF_WIN_H", 480)
    )
    if not init_res.connected or init_res.capture is None:
        print(f"[HandTracker Error] ({init_res.error_category}) {init_res.error_message}")
        return

    cam = init_res.capture
    handOp = HandOperations()

    try:
        while True:
            ret, frame = cam.read()
            if not is_valid_frame(ret, frame):
                break
            frame = cv2.flip(frame, 1)
            frame = handOp.findHands(frame)
            lmList, bbox = handOp.findPosition(frame)
            upList = handOp.fingersUp()
            if upList:
                cv2.putText(frame, f"Fingers: {upList}", (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
            cv2.imshow("Hand Operations Test", frame)

            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    finally:
        cam.release()
        cv2.destroyAllWindows()
        handOp.close()

# Alias for modern architectural naming
HandTracker = HandOperations

if __name__ == "__main__":
    main()