# Optuna: подбор гиперпараметров на про-уровне

Гайд для связки **Optuna + LightGBM + кросс-валидация**. Идём от идеи к продвинутым приёмам: как Optuna устроена внутри, как писать objective правильно, как ускорять поиск и не обмануть самого себя.

## Содержание

1. [Зачем нужен подбор параметров](#1-зачем-нужен-подбор-параметров)
2. [Словарь: study, trial, objective, sampler, pruner](#2-словарь)
3. [Минимальный пример без ML](#3-минимальный-пример-без-ml)
4. [Как Optuna выбирает следующую пробу (TPE)](#4-как-optuna-выбирает-следующую-пробу-tpe)
5. [Базовый пример: LightGBM + CV](#5-базовый-пример-lightgbm--cv)
6. [Пространство поиска: все виды suggest](#6-пространство-поиска-все-виды-suggest)
7. [Проблема learning_rate и n_estimators](#7-проблема-learning_rate-и-n_estimators)
8. [Pruning: останавливаем плохие пробы раньше](#8-pruning-останавливаем-плохие-пробы-раньше)
9. [Воспроизводимость и seed](#9-воспроизводимость-и-seed)
10. [Анализ результатов](#10-анализ-результатов)
11. [Хранилище, продолжение поиска, параллельность](#11-хранилище-продолжение-поиска-параллельность)
12. [Подводные камни](#12-подводные-камни)
13. [Готовый шаблон](#13-готовый-шаблон)
14. [Шпаргалка](#14-шпаргалка)

---

## 1. Зачем нужен подбор параметров

У LightGBM много параметров, и они влияют друг на друга:

| Параметр | За что отвечает |
|---|---|
| `learning_rate` | размер шага каждого дерева |
| `num_leaves` | сложность одного дерева |
| `min_child_samples` | минимум объектов в листе (защита от переобучения) |
| `subsample` | доля строк для каждого дерева |
| `colsample_bytree` | доля признаков для каждого дерева |
| `reg_lambda` | L2-регуляризация |

Варианты поиска:

- **Вручную**: долго, и результат зависит от интуиции.
- **Grid search** (полный перебор по сетке): при 6 параметрах по 5 значений это 5⁶ = 15 625 моделей.
- **Random search**: лучше сетки, но не использует результаты прошлых проб.
- **Optuna**: каждая следующая проба выбирается с учётом всех предыдущих, плюс есть ранняя остановка плохих проб.

Идея: **Optuna превращает подбор параметров в задачу оптимизации чёрного ящика.** Ей не нужно знать, что внутри модели. Она видит только пары «параметры → число».

---

## 2. Словарь

| Понятие | Что это |
|---|---|
| **objective** | Ваша функция. Принимает `trial`, возвращает число (ошибку или качество). |
| **trial** | Одна проба: один набор параметров и один результат. |
| **study** | Всё исследование: список всех проб и логика поиска. |
| **sampler** | Алгоритм, который выбирает параметры для следующей пробы. По умолчанию `TPESampler`. |
| **pruner** | Алгоритм, который досрочно останавливает безнадёжные пробы. По умолчанию `MedianPruner`. |
| **storage** | Где хранить study (в памяти, SQLite, PostgreSQL). |

Схема работы:

```
            ┌────────────────────────────────────────┐
            │                 study                  │
            │                                        │
            │   sampler ──► trial ──► objective      │
            │      ▲           │          │          │
            │      │           │     (модель, CV)    │
            │      │           ▼          │          │
            │      └──── результат ◄──────┘          │
            │                                        │
            │   pruner: «эта проба уже хуже          │
            │            медианы, стоп»              │
            └────────────────────────────────────────┘
```

---

## 3. Минимальный пример без ML

Сначала убедимся, что понимаем механику на простой функции. Найдём минимум `f(x, y) = (x - 2)² + (y + 1)²`. Ответ известен: `x=2, y=-1`.

```python
import optuna

def objective(trial):
    x = trial.suggest_float("x", -10, 10)
    y = trial.suggest_float("y", -10, 10)
    return (x - 2) ** 2 + (y + 1) ** 2

study = optuna.create_study(direction="minimize")
study.optimize(objective, n_trials=100)

print(study.best_value)   # близко к 0
print(study.best_params)  # {'x': ~2.0, 'y': ~-1.0}
```

Что здесь происходит:

1. `create_study` создаёт пустое исследование.
2. `optimize` 100 раз вызывает `objective`, каждый раз с новым `trial`.
3. Внутри `objective` вызов `trial.suggest_float("x", -10, 10)` означает «Optuna, дай мне значение x из этого диапазона». Какое именно, решает sampler.
4. Возвращённое число записывается в study, и sampler учтёт его в следующих пробах.

Чтобы убедиться, что поиск «умнее случайного», посмотрите на историю:

```python
for t in study.trials[:5]:
    print(t.number, t.params, t.value)   # первые пробы: разброс по всему диапазону
for t in study.trials[-5:]:
    print(t.number, t.params, t.value)   # последние: кучкуются около (2, -1)
```

---

## 4. Как Optuna выбирает следующую пробу (TPE)

### 4.1. Общая идея

Обычный подход (байесовская оптимизация с гауссовыми процессами) моделирует `ошибка = f(параметры)`. **TPE** идёт с другой стороны: он моделирует, **«какие параметры были у хороших проб, а какие у плохих»**.

### 4.2. Шаги алгоритма

1. **Стартовая фаза.** Первые `n_startup_trials` проб (по умолчанию 10) выбираются случайно. Данных пока мало, чтобы что-то моделировать.
2. **Разделение.** Все прошлые пробы сортируются по результату и делятся на две группы:
   - `good`: лучшая часть (примерно верхние 10–25%),
   - `bad`: все остальные.
3. **Два распределения.** Для каждого параметра строятся:
   - `l(x)`: плотность значений параметра среди `good`,
   - `g(x)`: плотность значений параметра среди `bad`.
4. **Кандидаты.** Из `l(x)` генерируется несколько кандидатов (по умолчанию 24).
5. **Выбор.** Берётся кандидат, у которого максимально отношение `l(x) / g(x)`. То есть значение, которое часто встречалось у хороших проб и редко у плохих.
6. Проба выполняется, результат добавляется в историю, и всё повторяется.

### 4.3. Пример на пальцах

Допустим, мы подбираем `num_leaves`, и после 10 случайных проб есть такие результаты:

| num_leaves | RMSE |
|---|---|
| 8 | 0.231 |
| 12 | 0.224 |
| 15 | 0.222 |
| 20 | 0.226 |
| 31 | 0.240 |
| 45 | 0.251 |
| 52 | 0.255 |
| 60 | 0.249 |
| 63 | 0.258 |
| 5 | 0.236 |

Хорошие пробы (RMSE < 0.227): значения 12, 15, 20 → они лежат в районе 12–20.
Плохие: 5, 8 (слишком мало) и 31–63 (слишком много).

TPE построит `l(x)` с горбом около 15 и `g(x)` с горбами на краях. Отношение `l/g` максимально около 13–18, и следующая проба скорее всего окажется там. Но не всегда: кандидаты генерируются случайно, так что исследование других областей продолжается.

### 4.4. Что из этого следует на практике

- **При `n_trials=20` половина проб это просто random search.** «Умная» часть начинается после 10-й пробы. Для реального подбора нужно 50–200 проб.
- **TPE обрабатывает параметры независимо** (по умолчанию). Он не знает, что `learning_rate` и `n_estimators` связаны. Если у вас сильные взаимосвязи, можно включить `multivariate=True`:

```python
sampler = optuna.samplers.TPESampler(multivariate=True, seed=42)
study = optuna.create_study(direction="minimize", sampler=sampler)
```

- **Диапазоны важны.** Если оптимум лежит вне диапазона, Optuna его не найдёт. Смотрите, не упирается ли `best_params` в границу (см. раздел 10).

---

## 5. Базовый пример: LightGBM + CV

Полный воспроизводимый пример на синтетических данных. Его можно запустить как есть.

```python
import numpy as np
import optuna
import lightgbm as lgb
from sklearn.datasets import make_regression
from sklearn.model_selection import KFold, cross_val_score

# ---------- данные ----------
X, y = make_regression(n_samples=2000, n_features=20, n_informative=10,
                       noise=10.0, random_state=0)

# ---------- валидация (один раз, для всех проб) ----------
cv = KFold(n_splits=5, shuffle=True, random_state=0)

# ---------- objective ----------
def objective(trial):
    params = dict(
        n_estimators=300,
        learning_rate=trial.suggest_float("learning_rate", 0.03, 0.2, log=True),
        num_leaves=trial.suggest_int("num_leaves", 4, 64),
        min_child_samples=trial.suggest_int("min_child_samples", 5, 60),
        subsample=trial.suggest_float("subsample", 0.5, 1.0),
        subsample_freq=1,
        colsample_bytree=trial.suggest_float("colsample_bytree", 0.4, 1.0),
        reg_lambda=trial.suggest_float("reg_lambda", 1e-3, 10, log=True),
        verbose=-1,
        random_state=0,
    )
    model = lgb.LGBMRegressor(**params)
    scores = cross_val_score(model, X, y, cv=cv,
                             scoring="neg_root_mean_squared_error")
    return -scores.mean()   # sklearn возвращает «минус ошибку», переворачиваем

# ---------- поиск ----------
optuna.logging.set_verbosity(optuna.logging.WARNING)   # меньше шума в выводе
study = optuna.create_study(
    direction="minimize",
    sampler=optuna.samplers.TPESampler(seed=42),
)
study.optimize(objective, n_trials=50)

print("Лучшая ошибка :", study.best_value)
print("Лучшие параметры:", study.best_params)

# ---------- финальная модель ----------
best = dict(study.best_params, n_estimators=300, subsample_freq=1,
            verbose=-1, random_state=0)
final_model = lgb.LGBMRegressor(**best).fit(X, y)
```

### Разбор по строкам

**Почему `return -scores.mean()`.**
`cross_val_score` с `neg_root_mean_squared_error` возвращает отрицательные значения (в sklearn «больше = лучше» для всех метрик). Мы меняем знак, чтобы получить обычный RMSE, и говорим Optuna `direction="minimize"`.

Альтернатива без смены знака: оставить `scores.mean()` и поставить `direction="maximize"`.

**Почему `cv` создаётся вне `objective`.**
Все пробы должны сравниваться на одних и тех же фолдах. Иначе разница между пробами будет смешиваться с разницей в разбиении, и сравнение станет нечестным. `random_state=0` фиксирует разбиение.

**Почему в конце нужно обучать модель заново.**
`study` хранит только параметры и оценки. Обученных моделей он не хранит. Финальную модель нужно обучить на всех данных с `best_params`.

**Почему `subsample_freq=1`.**
В LightGBM `subsample` (bagging_fraction) работает, только если `subsample_freq > 0`. Без этого параметр `subsample` будет игнорироваться, и Optuna будет «подбирать» параметр, который ни на что не влияет.

---

## 6. Пространство поиска: все виды suggest

### 6.1. Основные методы

```python
# вещественное число
trial.suggest_float("subsample", 0.5, 1.0)

# вещественное, логарифмическая шкала
trial.suggest_float("learning_rate", 0.01, 0.3, log=True)

# вещественное с шагом (сетка)
trial.suggest_float("colsample_bytree", 0.4, 1.0, step=0.1)

# целое
trial.suggest_int("num_leaves", 4, 64)

# целое, логарифмическая шкала
trial.suggest_int("n_estimators", 100, 3000, log=True)

# выбор из списка
trial.suggest_categorical("boosting_type", ["gbdt", "dart"])
```

### 6.2. Когда нужен `log=True`

Лог-шкала нужна для параметров, которые имеют смысл «в разы»: `learning_rate`, `reg_lambda`, `reg_alpha`, `n_estimators` (на широком диапазоне).

Пример: диапазон `learning_rate` от 0.01 до 0.1.

- **Линейная шкала:** половина проб попадёт в 0.055–0.1, и только 10% в 0.01–0.02. Область маленьких шагов почти не исследована.
- **Логарифмическая шкала:** пробы равномерно распределены по порядкам: 0.01–0.02, 0.02–0.04, 0.04–0.08 получают примерно равное внимание.

Правило: если разница между 0.01 и 0.02 так же важна, как между 0.05 и 0.1, нужен `log=True`.

### 6.3. Условные параметры

Некоторые параметры существуют только при определённом выборе другого. Optuna позволяет делать это обычным `if`:

```python
def objective(trial):
    boosting = trial.suggest_categorical("boosting_type", ["gbdt", "dart"])

    params = dict(
        boosting_type=boosting,
        learning_rate=trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
        num_leaves=trial.suggest_int("num_leaves", 4, 64),
        verbose=-1,
    )

    if boosting == "dart":
        # эти параметры есть только у dart
        params["drop_rate"] = trial.suggest_float("drop_rate", 0.05, 0.3)
        params["skip_drop"] = trial.suggest_float("skip_drop", 0.2, 0.8)

    model = lgb.LGBMRegressor(**params)
    ...
```

Это одно из главных преимуществ Optuna над `GridSearchCV`: пространство поиска задаётся кодом, а не словарём, поэтому оно может быть любой формы.

### 6.4. Разумные диапазоны для LightGBM

| Параметр | Диапазон | Шкала |
|---|---|---|
| `learning_rate` | 0.01 – 0.2 | log |
| `num_leaves` | 4 – 128 | linear (int) |
| `max_depth` | 3 – 12 (или -1) | linear (int) |
| `min_child_samples` | 5 – 100 | linear (int) |
| `subsample` | 0.5 – 1.0 | linear |
| `colsample_bytree` | 0.3 – 1.0 | linear |
| `reg_alpha` | 1e-3 – 10 | log |
| `reg_lambda` | 1e-3 – 10 | log |
| `min_split_gain` | 0 – 1 | linear |

На маленьких данных (до нескольких тысяч строк) верхние границы `num_leaves` лучше урезать: 4–32.

---

## 7. Проблема learning_rate и n_estimators

### 7.1. В чём проблема

Эти два параметра работают как пара: **малый шаг требует много деревьев, большой шаг мало.**

Если зафиксировать `n_estimators=300` и дать Optuna свободу в `learning_rate` от 0.01:

- при `lr=0.01` 300 деревьев почти наверняка недообучатся (модель не успеет дойти до минимума),
- Optuna увидит большую ошибку и решит, что маленький шаг «плохой»,
- хотя на самом деле просто деревьев мало.

То есть результат отражает не качество параметра, а артефакт фиксации.

### 7.2. Решение: early stopping внутри каждой пробы

Ставим `n_estimators` с запасом (например, 2000) и позволяем модели остановиться, когда ошибка на валидации перестала улучшаться. Тогда каждая проба получает «своё» оптимальное число деревьев.

Для этого нужен ручной цикл по фолдам (в `cross_val_score` нельзя переsать `eval_set`):

```python
def objective(trial):
    params = dict(
        n_estimators=2000,                      # с запасом
        learning_rate=trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
        num_leaves=trial.suggest_int("num_leaves", 4, 64),
        min_child_samples=trial.suggest_int("min_child_samples", 5, 60),
        subsample=trial.suggest_float("subsample", 0.5, 1.0),
        subsample_freq=1,
        colsample_bytree=trial.suggest_float("colsample_bytree", 0.4, 1.0),
        reg_lambda=trial.suggest_float("reg_lambda", 1e-3, 10, log=True),
        verbose=-1,
        random_state=0,
    )

    rmses, best_iters = [], []
    for tr_idx, va_idx in cv.split(X):
        X_tr, X_va = X[tr_idx], X[va_idx]
        y_tr, y_va = y[tr_idx], y[va_idx]

        model = lgb.LGBMRegressor(**params)
        model.fit(
            X_tr, y_tr,
            eval_set=[(X_va, y_va)],
            eval_metric="rmse",
            callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)],
        )
        pred = model.predict(X_va)
        rmses.append(np.sqrt(np.mean((y_va - pred) ** 2)))
        best_iters.append(model.best_iteration_)

    # запоминаем среднее число деревьев, оно понадобится для финальной модели
    trial.set_user_attr("best_n_estimators", int(np.mean(best_iters)))
    return float(np.mean(rmses))
```

После поиска:

```python
best = dict(study.best_params)
best["n_estimators"] = study.best_trial.user_attrs["best_n_estimators"]
final_model = lgb.LGBMRegressor(**best, subsample_freq=1, verbose=-1, random_state=0)
final_model.fit(X, y)
```

### 7.3. Нюанс: небольшая утечка

Здесь валидационный фолд одновременно используется и для early stopping, и для оценки ошибки. Это делает оценку чуть оптимистичной. Для сравнения проб между собой это обычно не мешает (смещение примерно одинаково у всех), но абсолютное значение `best_value` нельзя считать честной оценкой качества. Честная оценка нужна на отдельной тестовой выборке (раздел 12).




тюююююююююююююююююююююююютттт

--- 

## 8. Pruning: останавливаем плохие пробы раньше

### 8.1. Идея

Большинство проб в поиске заведомо плохие, и это видно уже после первого-второго фолда. Зачем считать остальные? **Pruner** смотрит на промежуточные результаты и снимает пробу, если она хуже медианы предыдущих на том же шаге.

### 8.2. Реализация: шаг = номер фолда

```python
def objective(trial):
    params = dict(
        n_estimators=2000,
        learning_rate=trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
        num_leaves=trial.suggest_int("num_leaves", 4, 64),
        min_child_samples=trial.suggest_int("min_child_samples", 5, 60),
        subsample=trial.suggest_float("subsample", 0.5, 1.0),
        subsample_freq=1,
        colsample_bytree=trial.suggest_float("colsample_bytree", 0.4, 1.0),
        reg_lambda=trial.suggest_float("reg_lambda", 1e-3, 10, log=True),
        verbose=-1,
        random_state=0,
    )

    rmses, best_iters = [], []
    for step, (tr_idx, va_idx) in enumerate(cv.split(X)):
        model = lgb.LGBMRegressor(**params)
        model.fit(
            X[tr_idx], y[tr_idx],
            eval_set=[(X[va_idx], y[va_idx])],
            callbacks=[lgb.early_stopping(50, verbose=False)],
        )
        pred = model.predict(X[va_idx])
        rmses.append(np.sqrt(np.mean((y[va_idx] - pred) ** 2)))
        best_iters.append(model.best_iteration_)

        # сообщаем Optuna промежуточный результат (среднее по уже посчитанным фолдам)
        trial.report(float(np.mean(rmses)), step)
        if trial.should_prune():
            raise optuna.TrialPruned()

    trial.set_user_attr("best_n_estimators", int(np.mean(best_iters)))
    return float(np.mean(rmses))


study = optuna.create_study(
    direction="minimize",
    sampler=optuna.samplers.TPESampler(seed=42),
    pruner=optuna.pruners.MedianPruner(n_startup_trials=5, n_warmup_steps=1),
)
study.optimize(objective, n_trials=100)
```

### 8.3. Параметры MedianPruner

| Параметр | Смысл |
|---|---|
| `n_startup_trials=5` | первые 5 проб не обрезаются (нужна база для сравнения) |
| `n_warmup_steps=1` | на первых `n` шагах каждой пробы обрезание отключено |

В данном случае шаг это фолд. С `n_warmup_steps=1` обрезание возможно начиная со второго фолда.

### 8.4. Сколько это экономит

Если ~50% проб обрезается после 2 фолдов из 5, то затраты падают примерно с 5 до (0.5 × 5 + 0.5 × 2) = 3.5 фолдов на пробу, то есть на 30%. На тяжёлых моделях и больших данных экономия существенно выше.

Статус обрезанных проб в study: `TrialState.PRUNED`. Их результаты в `best_value` не попадают.

### 8.5. Альтернативы

- `SuccessiveHalvingPruner` и `HyperbandPruner`: агрессивнее, подходят, когда у проб много шагов (например, эпохи нейросети).
- `NopPruner`: ничего не обрезает.

---

## 9. Воспроизводимость и seed

Источников случайности три, и фиксировать нужно все:

```python
SEED = 42

# 1. Sampler Optuna
sampler = optuna.samplers.TPESampler(seed=SEED)

# 2. Разбиение на фолды
cv = KFold(n_splits=5, shuffle=True, random_state=SEED)

# 3. Сама модель
model = lgb.LGBMRegressor(..., random_state=SEED)
```

Если забыть любой из них, два запуска дадут разные результаты.

Две оговорки:

- **Параллельный запуск** (`n_jobs > 1`, раздел 11) делает порядок проб недетерминированным, даже при заданном seed.
- LightGBM при многопоточности иногда даёт мелкие различия в последних знаках. Для полной детерминизма можно задать `deterministic=True` и `force_row_wise=True`.

---

## 10. Анализ результатов

### 10.1. Таблица всех проб

```python
df = study.trials_dataframe()
print(df.sort_values("value").head(10))
```

В таблице есть колонки `value`, `params_*`, `state` (COMPLETE / PRUNED), `duration`, `user_attrs_*`.

### 10.2. Графики (нужен `pip install plotly`)

```python
from optuna.visualization import (
    plot_optimization_history,
    plot_param_importances,
    plot_slice,
    plot_parallel_coordinate,
)

plot_optimization_history(study).show()   # как ошибка уменьшается с номером пробы
plot_param_importances(study).show()      # какие параметры реально важны
plot_slice(study).show()                  # ошибка vs значение каждого параметра
plot_parallel_coordinate(study).show()    # связи между параметрами
```

Как читать:

- **optimization_history**: если лучшая кривая плоская уже с 30-й пробы, дальнейшие пробы бесполезны. Если ещё идёт вниз, нужно больше проб.
- **param_importances**: показывает, какие параметры сильнее всего влияют на результат. Параметры с нулевой важностью можно зафиксировать и убрать из поиска, тогда поиск пойдёт быстрее.
- **slice**: если точки лучших проб прижаты к границе диапазона, расширьте диапазон.

### 10.3. Проверка «упёрлись ли в границу»

```python
ranges = {"learning_rate": (0.01, 0.2), "num_leaves": (4, 64)}
for name, (lo, hi) in ranges.items():
    v = study.best_params[name]
    if v < lo + 0.05 * (hi - lo) or v > hi - 0.05 * (hi - lo):
        print(f"⚠ {name}={v} у границы диапазона [{lo}, {hi}], расширьте его")
```

### 10.4. Топ-N проб, а не только лучшая

Лучшая проба может быть лучшей по случайности. Посмотрите на топ-5: если параметры у них похожи, вы нашли настоящую область. Если разные, поверхность плоская, и разница между пробами в пределах шума.

---

## 11. Хранилище, продолжение поиска, параллельность

### 11.1. SQLite: сохранять и продолжать

```python
study = optuna.create_study(
    study_name="lgbm_tuning",
    storage="sqlite:///optuna.db",
    direction="minimize",
    sampler=optuna.samplers.TPESampler(seed=42),
    load_if_exists=True,        # если исследование уже есть, продолжаем его
)
study.optimize(objective, n_trials=50)
```

Запустили, прервали, запустили снова: Optuna продолжит с накопленной историей, а не с нуля. Результаты не теряются при падении ноутбука.

### 11.2. Параллельный запуск

```python
study.optimize(objective, n_trials=100, n_jobs=4)   # 4 потока в одном процессе
```

Для LightGBM есть нюанс: сама модель уже использует несколько потоков. Если поставить `n_jobs=4` в Optuna и не ограничить потоки модели, они будут мешать друг другу. Лучше так:

```python
lgb.LGBMRegressor(..., n_jobs=1)          # модель в один поток
study.optimize(objective, n_trials=100, n_jobs=4)  # параллельность на уровне проб
```

Для нескольких процессов или машин запускайте один и тот же скрипт несколько раз с общим `storage` (SQLite для простого случая, PostgreSQL / MySQL для серьёзного). Каждый процесс будет брать пробы из одного study.

### 11.3. Ограничение по времени

```python
study.optimize(objective, timeout=600)       # не больше 10 минут
study.optimize(objective, n_trials=200, timeout=600)  # что наступит раньше
```

### 11.4. Подсказать стартовую точку

Если у вас уже есть разумные параметры (baseline), можно добавить их как первую пробу:

```python
study.enqueue_trial({
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 20,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "reg_lambda": 1.0,
})
study.optimize(objective, n_trials=50)
```

Тогда Optuna гарантированно проверит baseline и найдёт улучшение относительно него (а не просто лучшее из случайного).

---

## 12. Подводные камни

### 12.1. Переобучение на CV

Чем больше проб, тем выше шанс, что лучший результат «выиграл» из-за удачного совпадения с вашими фолдами. `best_value` смещён в оптимистичную сторону.

**Лечение:** отложить тестовую выборку, которую Optuna никогда не видит.

```python
from sklearn.model_selection import train_test_split

X_dev, X_test, y_dev, y_test = train_test_split(X, y, test_size=0.2, random_state=0)

# Optuna работает только на X_dev (внутри CV)
study.optimize(objective_on_dev, n_trials=100)

# финальная модель и честная оценка на X_test
final = lgb.LGBMRegressor(**best).fit(X_dev, y_dev)
test_rmse = np.sqrt(np.mean((y_test - final.predict(X_test)) ** 2))
print("Честная ошибка:", test_rmse)
```

Если `test_rmse` заметно хуже `best_value`, значит, поиск подогнался под CV.

### 12.2. Утечка данных в CV

Если до кросс-валидации вы делаете что-то, что «видит» все данные (масштабирование, target encoding, отбор признаков по корреляции с таргетом), оценка будет завышена. Всё такое должно происходить **внутри** фолда, обычно через `sklearn.pipeline.Pipeline`.

### 12.3. Неподходящая схема CV

| Данные | Схема |
|---|---|
| Независимые строки | `KFold(shuffle=True)` |
| Классификация с дисбалансом | `StratifiedKFold` |
| Несколько строк одного объекта (пользователь, пациент) | `GroupKFold` |
| Временной ряд | `TimeSeriesSplit` (без перемешивания!) |

Неправильная схема даёт красивые цифры при подборе и провал на новых данных.

### 12.4. Слишком маленькое число проб

Для 6–8 параметров ориентир такой: 20 проб это демонстрация, 50–100 разумный минимум, 200+ для серьёзного поиска.

### 12.5. Шум метрики

Если разница между лучшими пробами 0.2175 и 0.2180, а стандартное отклонение по фолдам 0.01, различия нет. Не гонитесь за четвёртым знаком. Смотрите `scores.std()` и можете даже добавлять его в objective как штраф:

```python
return float(np.mean(rmses) + 0.5 * np.std(rmses))   # предпочитаем стабильные настройки
```

### 12.6. Слишком широкие диапазоны

Чем шире пространство, тем больше проб нужно. Если вы знаете, что `num_leaves=500` на ваших 3000 строках бессмысленно, не включайте его в диапазон.

### 12.7. Забыть обучить финальную модель

`study.best_params` это только словарь. Модель нужно создать и обучить заново, включая те параметры, которые вы фиксировали вне `suggest_*` (например, `n_estimators`, `subsample_freq`, `verbose`).

---

## 13. Готовый шаблон

Копируйте и меняйте данные и диапазоны.

```python
import numpy as np
import optuna
import lightgbm as lgb
from sklearn.model_selection import KFold, train_test_split

SEED = 42
optuna.logging.set_verbosity(optuna.logging.WARNING)

# ---------- данные ----------
# X, y = ...   (numpy-массивы; для pandas используйте .iloc внутри цикла)
X_dev, X_test, y_dev, y_test = train_test_split(X, y, test_size=0.2, random_state=SEED)

cv = KFold(n_splits=5, shuffle=True, random_state=SEED)


def rmse(a, b):
    return float(np.sqrt(np.mean((a - b) ** 2)))


# ---------- objective ----------
def objective(trial):
    params = dict(
        n_estimators=2000,
        learning_rate=trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
        num_leaves=trial.suggest_int("num_leaves", 4, 64),
        min_child_samples=trial.suggest_int("min_child_samples", 5, 60),
        subsample=trial.suggest_float("subsample", 0.5, 1.0),
        subsample_freq=1,
        colsample_bytree=trial.suggest_float("colsample_bytree", 0.4, 1.0),
        reg_lambda=trial.suggest_float("reg_lambda", 1e-3, 10, log=True),
        reg_alpha=trial.suggest_float("reg_alpha", 1e-3, 10, log=True),
        n_jobs=1,
        verbose=-1,
        random_state=SEED,
    )

    scores, iters = [], []
    for step, (tr, va) in enumerate(cv.split(X_dev)):
        model = lgb.LGBMRegressor(**params)
        model.fit(
            X_dev[tr], y_dev[tr],
            eval_set=[(X_dev[va], y_dev[va])],
            callbacks=[lgb.early_stopping(50, verbose=False)],
        )
        scores.append(rmse(y_dev[va], model.predict(X_dev[va])))
        iters.append(model.best_iteration_)

        trial.report(float(np.mean(scores)), step)
        if trial.should_prune():
            raise optuna.TrialPruned()

    trial.set_user_attr("best_n_estimators", int(np.mean(iters)))
    return float(np.mean(scores))


# ---------- поиск ----------
study = optuna.create_study(
    study_name="lgbm_tuning",
    storage="sqlite:///optuna.db",
    load_if_exists=True,
    direction="minimize",
    sampler=optuna.samplers.TPESampler(seed=SEED, multivariate=True),
    pruner=optuna.pruners.MedianPruner(n_startup_trials=10, n_warmup_steps=1),
)

# baseline как первая проба
study.enqueue_trial({
    "learning_rate": 0.05, "num_leaves": 31, "min_child_samples": 20,
    "subsample": 0.8, "colsample_bytree": 0.8,
    "reg_lambda": 1.0, "reg_alpha": 0.01,
})

study.optimize(objective, n_trials=100, n_jobs=4)

# ---------- итог ----------
print("CV RMSE (оптимистичная):", study.best_value)
print("Параметры:", study.best_params)

# ---------- финальная модель и честная оценка ----------
best = dict(study.best_params)
best["n_estimators"] = study.best_trial.user_attrs["best_n_estimators"]

final = lgb.LGBMRegressor(**best, subsample_freq=1, verbose=-1, random_state=SEED)
final.fit(X_dev, y_dev)
print("Test RMSE (честная):", rmse(y_test, final.predict(X_test)))

# для боевой модели можно переобучить на всех данных
final_all = lgb.LGBMRegressor(**best, subsample_freq=1, verbose=-1, random_state=SEED)
final_all.fit(X, y)
```

---

## 14. Шпаргалка

**Что запомнить:**

- Optuna это внешний цикл, а валидация (CV) внутренний. Optuna знает только число, которое вернул `objective`.
- TPE первые ~10 проб случайный, потом сужает поиск к областям, где были хорошие пробы.
- `log=True` для параметров, которые меняются в разы (`learning_rate`, `reg_*`).
- Связка `learning_rate` и `n_estimators`: ставьте `n_estimators` с запасом и используйте early stopping, а число деревьев берите из `best_iteration_`.
- Фиксируйте три seed: sampler, KFold, модель.
- Pruning экономит 30–70% времени на плохих пробах.
- `best_value` оптимистичен. Честную оценку даёт отложенный тест.
- Параметры, не включённые в `suggest_*`, нужно добавлять в финальную модель вручную.
- Смотрите `plot_param_importances` и `plot_slice`: они показывают, что стоит расширить, а что зафиксировать.

**Сколько проб:**

| Ситуация | n_trials |
|---|---|
| Проверить, что код работает | 10–20 |
| Нормальный подбор, 5–8 параметров | 50–100 |
| Серьёзная настройка, большое пространство | 200–500 |

**Типичные ошибки:**

| Симптом | Причина |
|---|---|
| Результат каждый раз разный | не зафиксирован seed (sampler / cv / модель) |
| Лучшие параметры у границы диапазона | диапазон слишком узкий |
| Маленький `learning_rate` всегда «проигрывает» | фиксированный `n_estimators` слишком мал |
| CV отличный, на тесте плохо | утечка данных или переобучение на CV |
| `subsample` ни на что не влияет | забыли `subsample_freq=1` |
| `n_jobs=4` работает медленнее | модель тоже многопоточная, поставьте `n_jobs=1` у модели |
