"""CMYK Spiral Art • 이 파일을 수정하고 저장한 뒤 main.py를 실행하세요."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 1. 입출력 ─ 빈 문자열이면 img의 최신 사진, 없으면 고흐 예제
IMAGE = ""  # "img/내 사진.jpg" 또는 "samples/Hokusai.jpg"
OUTPUT = ROOT / "results"
FRAME = "circle"  # "circle" 중앙 원 / "full" 전체 사각형
SIZE = 3072  # 긴 변, 픽셀
PAPER_MM = 180.0  # 여백 제외한 그림 지름 또는 긴 변
MARGIN = 0.02  # 긴 변 기준 한쪽 여백 비율
PITCH_MM = 1.05  # 회전당 반지름 증가량. 고정 레인 간격은 이 값의 1/4
STEP_MM = 0.085  # 경로 샘플 간격
SAMPLES = 5  # 픽셀당 SAMPLES × SAMPLES 면적 적분

# 2. 재생 ─ 창에서도 두 모드를 전환할 수 있습니다.
PLAY_MODE = "simultaneous"  # "simultaneous" 동시 / "sequential" 순차
COLOR_ORDER = "CMYK"  # 예: "KCMY", "YMCK"
SHOW_WINDOW = True  # 브라우저에서 로컬 작업실 열기
FOLLOW = True  # 색마다 중심에서 줌아웃
SECONDS = 42  # 네 색을 모두 끝내는 총 시간
FPS = 30
MOVIE_SIZE = 1080
MOVIE_PRESET = "veryfast"  # H.264 압축 속도. 용량 우선이면 "slow"
MOVIE_CRF = 15  # 낮을수록 고화질, 파일 커짐
EXPORT_BOTH = False  # 영상 저장 시 두 모드 영상을 모두 만들지 여부

# 3. 도구와 종이 ─ 아래는 실측 전의 가정입니다. mm 단위, 배열은 늘 C M Y K 순서
DEVICE = "pen"  # "pen" 가변 펜 / "printer" 폭 양자화 / "ideal" 번짐 없음
PAPER_ABSORPTION = 0.35  # 상대 흡수 지수 0~1. 0이면 종이로 인한 추가 퍼짐 없음
PAPER = "#fffefa"  # 종이색
INKS = ("#009ad2", "#dc1769", "#ffce22", "#171824")
DENSITY_LOSS = 0.12  # 흡수 지수 1에서 광학 농도 감소율
STATE_COLORS = {}  # 실측 sRGB 패치로 일부 덮어쓰기. 예 {"CM":"#384a88"}
MIN_WIDTH_MM = 0.027  # 접촉 폭 하한. 0이면 잉크 꺼짐 허용
MAX_WIDTH_MM = 1.05  # 접촉 폭 상한
NIB_SCALE = (1.0, 1.0, 1.0, 1.0)  # 펜마다 위 접촉 폭 범위에 곱하는 비율
PRESSURE_EXPONENT = (1.30, 1.25, 1.20, 1.35)
BLEED_MM = (0.050, 0.045, 0.055, 0.040)  # 흡수 1, 최대 필압, 30 mm/s에서 한쪽 퍼짐
SPEED_MM_S = 30.0  # 실제 펜의 가정 속도. 영상 시간과 독립
PRINTER_DPI = 600  # 프린터의 폭 단계
DOT_GAIN_MM = (0.040, 0.035, 0.045, 0.030)  # 흡수 1일 때 한쪽 도트 확장

# 4. 선폭 초기값과 공간 배분
LANES = "adaptive"  # "adaptive" 경계 이동 / "fixed" 4등분 고정
ALLOW_OVERPRINT = True  # 명목 레인보다 넓게 명령하는 것을 허용
OVERPRINT_LIMIT = 1.85  # 레인 폭 대비 최대 명령 배율
RESERVE = 0.025  # 한 색에 남겨둘 최소 피치 비율
CENTER_TURNS = 1.50  # 균등 출발에서 가변 배치로 이행하는 회전 수
TONE = 0.58  # 초기 분해 전 명암 지수. 목표 원본에는 적용하지 않음
PRESSURE = 0.98  # 초기 선폭 명령 배율

# 5. 역최적화 ─ 최종 채택은 출력 해상도에서 검증한 평균 ΔE00 기준
OPTIMIZE = True
ITERATIONS = 6
SEARCH_SIZE = 640  # 후보를 빠르게 검사할 긴 변
SEARCH_SAMPLES = 5
VIEW_SIGMA_MM = 0.55  # 원본과 결과를 볼 때 동일하게 적용하는 가우스 필터 σ
WIDTH_RATE = 0.80  # 선폭 수정 강도
LANE_RATE = 0.55  # 레인 재배분 강도. 0이면 초기 위치 유지
SMOOTH_MM = 0.27  # 나선 진행 방향 보정량의 평활화 길이
METRIC_SIZE = 448  # 색차 평가 격자의 긴 변, 픽셀

# 6. 화질 및 카메라
NATIVE_SIZE = True  # 원본이 더 크면 입력 크기까지 PNG 긴 변 확대
NATIVE_LIMIT = 4096  # 자동 해상도 상한. SIZE로 직접 지정할 수도 있음
AUTO_SAMPLE = True  # 얇은 잉크 선을 기준으로 미세 격자 수 상향
GRID_LIMIT = 16384  # 자동 설정에서 미세 격자 긴 변의 목표 상한
DETAIL_WEIGHT = 0.55  # 0~1, 경계와 잔무늬를 보존하는 보정 강도
ZOOM_START = 0.095  # 처음 보이는 화면의 비율
ZOOM_RESET = 0.09  # 순차 모드의 색 전환에 쓸 구간 비율
SAVE_PATHS = False  # 대용량 경로 배열도 저장할 때만 True
AUTOPLAY = True  # 첫 미리보기 후 자동으로 그리기
DRAFT_SIZE = 960  # 작업 중 미리보기만 해당
DRAFT_STEPS = 2  # 미리보기에서 최적화 반복 상한

# 7. FDM용 원형 입체판. 노즐 폭 이상으로 레인 재분배
FDM_DIAMETER = 200.0  # 원형 지름 또는 전체 사진의 긴 변 (mm)
NOZZLE_MM = 0.4
FDM_PITCH_FACTOR = 8.0
BASE_MM = 0.4
RELIEF_MM = 0.2
BASE_INK = 3  # C=0, M=1, Y=2, K=3
FDM_LIGHT_STUDY = False  # 같은 원판에서 조명 방향 8개를 비교한 HTML과 CSV 저장
FDM_COMPARE = False  # 1 mm와 3 mm 모자이크 3MF도 함께 생성
HEADLESS_FORMAT = "png"  # 화면 없이 실행 시 png / mp4 / 3mf / svg / html

# 8. FDM 광학 모델. 실측 전 예시값이며 순서는 C, M, Y, K입니다.
FDM_OPTICAL = True  # False이면 기존 종이 점유율로 형상 결정
FILAMENT_COLORS = ("#009ad2", "#dc1769", "#ffce22", "#171824")  # 두꺼운 시편의 확산색
FDM_FINISH = "satin"  # matte / satin / glossy. 슬라이서 재질 프로필과 별개
FDM_ROUGHNESS = (1.00, 1.03, 0.97, 1.05)  # 표면 거칠기 배율
FDM_IOR = (1.46, 1.46, 1.46, 1.46)  # 가정한 굴절률
FDM_ATTENUATION = (4.4, 5.0, 3.6, 9.0)  # 유효 감쇠계수 /mm
FDM_OPACITY = 1.0  # 감쇠계수 공통 배율
FDM_ANISOTROPY = 0.42  # 나선 결 방향에 따른 광택
FDM_FLOW = (1.0, 1.0, 1.0, 1.0)  # 실측 상대 압출량. 프린터 설정은 변경하지 않음
FDM_SPREAD_MM = (0.012, 0.010, 0.015, 0.009)  # 한쪽 가장자리의 유효 번짐
FDM_LAYER_MM = 0.20  # 실제 슬라이서 레이어 높이에 맞출 것
FDM_LIGHT = "#fffaf4"
FDM_LIGHT_ANGLE = 38.0  # 법선에서 잰 각도
FDM_LIGHT_AZIMUTH = 135.0  # 오른쪽 0°, 위쪽 90°
FDM_VIEW_ANGLE = 12.0
FDM_VIEW_AZIMUTH = 315.0
FDM_AMBIENT = 0.48  # 균일한 주변광 비율
FDM_BACKDROP = "#e4e4e4"  # 원판 아래 바닥의 확산색
FDM_SCATTER_MM = 0.085  # 필라멘트 내부의 횡방향 광 확산 근사
FDM_DISTANCE_MM = 1600.0  # 관찰 거리
FDM_ACUITY_ARCMIN = 2.0  # 관찰 필터의 각 표준편차
# 백색 확산광 아래 출력 시편의 색. (받침 색인, 받침 두께, 색상층 두께)별로 등록
# 예시 형식 {(3,0.4,0.2): ("#008bb0","#c82463","#dbac20","#191925")}
FDM_SWATCHES = {}
