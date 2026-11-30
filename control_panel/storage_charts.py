"""Geometria dos gráficos da tela de Armazenamento do painel.

Tudo aqui é cálculo puro (sem banco): recebe números e devolve coordenadas e
caminhos SVG prontos para o template. Os números vão como string com ponto
decimal (`_n`), porque o locale pt-br trocaria o ponto por vírgula ao
interpolar no SVG.
"""
import math
from datetime import timedelta

# Ordem fixa das cores categóricas (ver CSS: --series-1 … --series-6).
SERIES_SLOTS = 6
OTHER_COLOR = 'var(--series-other)'


def _n(value):
    return f"{round(value, 2):g}"


def format_bytes_br(num_bytes):
    value = float(num_bytes)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if abs(value) < 1024 or unit == 'TB':
            casas = 0 if unit == 'B' else (1 if abs(value) >= 100 else 2)
            return f"{value:.{casas}f} {unit}".replace('.', ',')
        value /= 1024


def format_percent_br(value, casas=1):
    return f"{value:.{casas}f}%".replace('.', ',')


def format_count_br(value):
    if value is None:
        return ''
    value = int(value)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f} mi".replace('.', ',')
    if value >= 1_000:
        return f"{value / 1_000:.1f} mil".replace('.', ',')
    return str(value)


# --------------------------------------------------------------------------
# Arcos (rosca e medidor)
# --------------------------------------------------------------------------

def _polar(cx, cy, r, angle):
    """Ângulo em graus, 0 = 12h, sentido horário."""
    rad = math.radians(angle)
    return cx + r * math.sin(rad), cy - r * math.cos(rad)


def arc_band(cx, cy, r_out, r_in, start, end):
    """Caminho SVG de um setor de anel entre os ângulos `start` e `end`."""
    sweep = end - start
    if sweep >= 359.99:
        # Anel completo: duas metades (um arco único de 360° não desenha).
        return arc_band(cx, cy, r_out, r_in, start, start + 180) + ' ' + \
            arc_band(cx, cy, r_out, r_in, start + 180, start + 360)
    large = 1 if sweep > 180 else 0
    x0, y0 = _polar(cx, cy, r_out, start)
    x1, y1 = _polar(cx, cy, r_out, end)
    x2, y2 = _polar(cx, cy, r_in, end)
    x3, y3 = _polar(cx, cy, r_in, start)
    return (
        f"M{_n(x0)} {_n(y0)} A{_n(r_out)} {_n(r_out)} 0 {large} 1 {_n(x1)} {_n(y1)} "
        f"L{_n(x2)} {_n(y2)} A{_n(r_in)} {_n(r_in)} 0 {large} 0 {_n(x3)} {_n(y3)} Z"
    )


def build_donut(segments, size=220, thickness=34, fmt=None):
    """`segments`: lista de dicts com `label`, `value` e `color`. `fmt`
    formata o valor (padrão: bytes). Devolve os setores com caminho,
    percentual e valor formatado."""
    fmt = fmt or format_bytes_br
    total = sum(max(s['value'], 0) for s in segments)
    if total <= 0:
        return None

    cx = cy = size / 2
    r_out = size / 2 - 2
    r_in = r_out - thickness
    angle = 0.0
    slices = []
    for seg in segments:
        value = max(seg['value'], 0)
        share = value / total
        sweep = share * 360
        item = dict(seg)
        item.update({
            'percent': format_percent_br(share * 100),
            'percent_raw': share * 100,
            'percent_css': _n(share * 100),
            'size': fmt(value),
            'path': arc_band(cx, cy, r_out, r_in, angle, angle + sweep) if sweep > 0.05 else '',
        })
        slices.append(item)
        angle += sweep

    return {
        'size': size,
        'center': _n(cx),
        'slices': slices,
        'total': fmt(total),
    }


def build_gauge(percent, warning=70, critical=90):
    """Medidor em meia-lua (de -90° a +90°)."""
    percent = min(max(percent, 0), 100)
    cx, cy = 150, 150
    r_out, r_in = 130, 100
    zone_out, zone_in = 142, 137

    def angle_for(p):
        return -90 + 180 * p / 100

    ticks = []
    for p in (0, warning, critical, 100):
        a = angle_for(p)
        x0, y0 = _polar(cx, cy, r_in - 6, a)
        x1, y1 = _polar(cx, cy, zone_out + 2, a)
        lx, ly = _polar(cx, cy, zone_out + 14, a)
        ticks.append({'x0': _n(x0), 'y0': _n(y0), 'x1': _n(x1), 'y1': _n(y1),
                      'lx': _n(lx), 'ly': _n(ly), 'label': f"{p}%"})

    nx, ny = _polar(cx, cy, r_out + 2, angle_for(percent))
    nx0, ny0 = _polar(cx, cy, r_in - 10, angle_for(percent))

    return {
        'track': arc_band(cx, cy, r_out, r_in, -90, 90),
        'value': arc_band(cx, cy, r_out, r_in, -90, angle_for(percent)) if percent > 0.2 else '',
        'zone_safe': arc_band(cx, cy, zone_out, zone_in, -90, angle_for(warning)),
        'zone_warning': arc_band(cx, cy, zone_out, zone_in, angle_for(warning), angle_for(critical)),
        'zone_critical': arc_band(cx, cy, zone_out, zone_in, angle_for(critical), 90),
        'ticks': ticks,
        'needle': {'x0': _n(nx0), 'y0': _n(ny0), 'x1': _n(nx), 'y1': _n(ny)},
    }


# --------------------------------------------------------------------------
# Linha / área ao longo do tempo
# --------------------------------------------------------------------------

def _nice_step(raw):
    if raw <= 0:
        return 1
    exp = 10 ** math.floor(math.log10(raw))
    for mult in (1, 2, 2.5, 5, 10):
        if raw <= mult * exp:
            return mult * exp
    return 10 * exp


def _byte_unit(max_bytes):
    for unit, factor in (('TB', 1024 ** 4), ('GB', 1024 ** 3), ('MB', 1024 ** 2), ('KB', 1024)):
        if max_bytes >= factor:
            return unit, factor
    return 'B', 1


def build_time_chart(series, kind='percent', width=720, height=360, chart_id='chart',
                     thresholds=(), fmt=None):
    """`series`: lista de (data, valor) já em ordem. `kind` = 'percent' (0–100),
    'bytes' (eixo em GB/MB) ou 'count' (inteiros; `fmt` formata a dica)."""
    if len(series) < 2:
        return None

    left, right, top, bottom = 64, 16, 16, 30
    plot_w = width - left - right
    plot_h = height - top - bottom

    values = [v for _, v in series]
    if kind == 'percent':
        y_max = 100
        unit, factor = '%', 1
        step = 25
    elif kind == 'count':
        unit, factor = '', 1
        step = max(1, math.ceil(_nice_step(max(values) / 4)))
        y_max = step * max(1, math.ceil(max(values) * 1.08 / step))
    else:
        unit, factor = _byte_unit(max(values))
        scaled_max = max(values) / factor
        step = _nice_step(scaled_max / 4)
        y_max = step * max(1, math.ceil(scaled_max * 1.08 / step)) * factor
        step = step * factor

    first_day, last_day = series[0][0], series[-1][0]
    span_days = max((last_day - first_day).days, 1)

    def x_for(day):
        return left + plot_w * (day - first_day).days / span_days

    def y_for(value):
        return top + plot_h * (1 - min(value, y_max) / y_max)

    points = []
    for day, value in series:
        points.append({
            'x': round(x_for(day), 2),
            'y': round(y_for(value), 2),
            'label': day.strftime('%d/%m/%Y'),
            'value': (fmt or (format_percent_br if kind == 'percent' else
                              format_bytes_br if kind == 'bytes' else str))(value),
        })

    line = 'M' + ' L'.join(f"{_n(p['x'])} {_n(p['y'])}" for p in points)
    base_y = _n(top + plot_h)
    area = f"{line} L{_n(points[-1]['x'])} {base_y} L{_n(points[0]['x'])} {base_y} Z"

    gridlines = []
    tick = 0
    while tick <= y_max + 1e-9:
        if kind == 'percent':
            label = f"{int(tick)}%"
        elif kind == 'count':
            label = str(int(tick))
        else:
            scaled = tick / factor
            label = (f"{scaled:g}".replace('.', ',') + f" {unit}") if tick else '0'
        gridlines.append({'y': _n(y_for(tick)), 'label': label})
        tick += step

    # Até 6 rótulos de data no eixo x, espaçados por igual.
    n_labels = min(6, len(series))
    idxs = sorted({round(i * (len(series) - 1) / max(n_labels - 1, 1)) for i in range(n_labels)})
    x_labels = [{'x': _n(points[i]['x']), 'label': series[i][0].strftime('%d/%m'),
                 'anchor': 'start' if i == 0 else ('end' if i == len(series) - 1 else 'middle')}
                for i in idxs]

    bands = []
    for value, css in thresholds:
        bands.append({'y': _n(y_for(value)), 'css': css,
                      'label': format_percent_br(value, 0) if kind == 'percent' else ''})

    return {
        'id': chart_id,
        'width': width,
        'height': height,
        'left': left,
        'right': _n(width - right),
        'top': top,
        'bottom': base_y,
        'plot_h': _n(plot_h),
        'plot_w': _n(plot_w),
        'line': line,
        'area': area,
        'gridlines': gridlines,
        'x_labels': x_labels,
        'thresholds': bands,
        'points': points,
        'last': dict(points[-1], cx=_n(points[-1]['x']), cy=_n(points[-1]['y'])),
    }


def build_sparkline(values, width=120, height=36):
    if len(values) < 2:
        return None
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    pad = 3
    step = (width - 2 * pad) / (len(values) - 1)
    coords = [(pad + i * step, pad + (height - 2 * pad) * (1 - (v - lo) / span)) for i, v in enumerate(values)]
    line = 'M' + ' L'.join(f"{_n(x)} {_n(y)}" for x, y in coords)
    area = f"{line} L{_n(coords[-1][0])} {height} L{_n(coords[0][0])} {height} Z"
    return {'width': width, 'height': height, 'line': line, 'area': area,
            'end_x': _n(coords[-1][0]), 'end_y': _n(coords[-1][1])}


# --------------------------------------------------------------------------
# Tendência
# --------------------------------------------------------------------------

def linear_trend_per_day(samples):
    """Inclinação (unidades por dia) da reta de mínimos quadrados sobre
    `samples` = [(datetime, valor)]. None se não houver dados suficientes."""
    if len(samples) < 2:
        return None
    t0 = samples[0][0]
    xs = [(t - t0).total_seconds() / 86400 for t, _ in samples]
    if xs[-1] - xs[0] < 0.5:  # menos de meio dia de histórico: não dá tendência
        return None
    ys = [v for _, v in samples]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def forecast_full(samples, free_bytes, now):
    """Quando o disco enche, mantendo o ritmo do período."""
    slope = linear_trend_per_day(samples)
    if slope is None:
        return {'state': 'sem_dados', 'headline': '—', 'detail': 'Histórico insuficiente para prever'}
    if slope <= 0:
        return {'state': 'estavel', 'headline': 'Estável',
                'detail': 'O uso de disco não está crescendo', 'slope': format_bytes_br(abs(slope))}
    days = free_bytes / slope
    if days > 3650:
        return {'state': 'estavel', 'headline': '+10 anos',
                'detail': f"Crescendo {format_bytes_br(slope)}/dia"}
    full_at = now + timedelta(days=days)
    return {
        'state': 'critico' if days < 30 else ('atencao' if days < 90 else 'ok'),
        'headline': (f"{int(days)} dias" if days >= 2 else '1 dia') if days >= 1 else 'menos de 1 dia',
        'detail': f"Por volta de {full_at:%d/%m/%Y} · +{format_bytes_br(slope)}/dia",
    }
