"""Step 11: EXPLORATORY unsupervised temporal 1D-CNN autoencoder (the proposal's temporal CNN,
made label-free). No KSPCB, no labels in training.

Experiment: does a small CNN autoencoder compress lake-year curves better than PCA, and do its
latent clusters recover the rule classes? Success criterion: lower masked reconstruction error
than PCA on held-out lakes across 5 seeds; otherwise reported plainly.

Samples: one per lake and complete water year (June-May) 2017-2025, intervention years and
excluded lakes removed. Input channels (12 months): S1 water fraction; CHIRPS rain log1p,
standardised with TRAINING-lake statistics; S2 water fraction and S2 NDVI (s2_ok months only,
else missing -> 0 in the input); an S2 observation mask. Loss: masked MSE over observed values.

Leakage audit: split by LAKE (all years of a lake on one side): 20 % held-out lakes, 15 % of the
remaining lakes for early stopping only. Normalisation fitted on training lakes only. Rain is
shared by neighbouring lakes (CHIRPS ~5 km cells), so held-out lakes are not fully independent
in that channel. Labels and classes are used only after training, to compare.

Run from the project root (after steps 02, 04):
    .venv\\Scripts\\python.exe scripts\\11_cnn_autoencoder.py
Outputs: outputs/cnn/*, outputs/web/lake_embedding.json
"""
from __future__ import annotations

import json
import logging
import random
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import sklearn  # noqa: E402
import torch  # noqa: E402
from sklearn.cluster import KMeans  # noqa: E402
from sklearn.decomposition import PCA  # noqa: E402
from sklearn.metrics import adjusted_rand_score, silhouette_score  # noqa: E402
from sklearn.mixture import GaussianMixture  # noqa: E402
from torch import nn  # noqa: E402

from lake_meta import excluded_lakes  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SERIES_CSV = ROOT / "outputs" / "monthly_series.csv"
YEAR_CLASSES_CSV = ROOT / "outputs" / "classification" / "lake_year_classes.csv"
LAKE_CLASSES_CSV = ROOT / "outputs" / "classification" / "lake_classes.csv"
OUT = ROOT / "outputs" / "cnn"
WEB = ROOT / "outputs" / "web"
CHANNELS = ["s1_water", "rain_z", "s2_water", "s2_ndvi"]
MONTH_LABELS = list("JJASONDJFMAM")  # June .. May
REFS = {"Jakkur": ("L006", None), "Nayandahalli": ("L114", 2022), "Bellandur": ("L001", None), "Varthur": ("L002", None)}
CLASS_COLORS = {"persistent open water": "#2a78d6", "weed-covered water": "#008300", "low water / dry vegetated bed": "#eda100"}

log = logging.getLogger("11_cnn")


@dataclass
class Config:
    split_seed: int = 42
    seeds: tuple[int, ...] = (0, 1, 2, 3, 4)
    holdout_frac: float = 0.20
    val_frac: float = 0.15
    latent: int = 4
    width: int = 16
    lr: float = 1e-3
    batch: int = 64
    max_epochs: int = 1000
    patience: int = 50
    k_range: tuple[int, ...] = (2, 3, 4, 5, 6)
    k_parsimony: float = 0.02
    gmm_range: tuple[int, ...] = tuple(range(1, 9))
    pca_em_iters: int = 100
    name_rules: dict = field(default_factory=lambda: {"persistent": 0.6, "partial": 0.25, "seasonal_range": 0.2,
                                                      "vegetated_ndvi": 0.4})


# ---------------------------------------------------------------- data
def samples() -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Index table, raw values (N, 4, 12) with NaN for missing S2, and the S2 mask (N, 12)."""
    s = pd.read_csv(SERIES_CSV)
    s = s[~s["lake_id"].isin(excluded_lakes()) & s["wy_complete"] & ~s["intervention_wy"]
          & s["water_year"].between(2017, 2025)].sort_values(["lake_id", "month"])
    rows, vals = [], []
    for (lid, wy), g in s.groupby(["lake_id", "water_year"]):
        if len(g) != 12:
            continue
        ok = g["s2_ok"].astype(bool).to_numpy()
        vals.append(np.stack([g["s1_water_frac"].to_numpy(float), np.log1p(g["rain_mm"].to_numpy(float)),
                              np.where(ok, g["s2_water_frac"], np.nan), np.where(ok, g["s2_ndvi_mean"], np.nan)]))
        rows.append({"lake_id": lid, "water_year": int(wy), "name": g["name"].iloc[0]})
    idx = pd.DataFrame(rows)
    raw = np.stack(vals).astype("float32")
    if np.isnan(raw[:, :2]).any():
        raise RuntimeError("S1 or rain missing in a complete water year")
    return idx, raw, ~np.isnan(raw[:, 2])


def split_lakes(idx: pd.DataFrame, cfg: Config) -> dict[str, np.ndarray]:
    """Lake-level split: held-out, validation (early stopping) and training sample indices."""
    rng = np.random.default_rng(cfg.split_seed)
    lakes = np.array(sorted(idx["lake_id"].unique()))
    rng.shuffle(lakes)
    n_hold = int(round(cfg.holdout_frac * len(lakes)))
    hold, rest = lakes[:n_hold], lakes[n_hold:]
    n_val = int(round(cfg.val_frac * len(rest)))
    val, train = rest[:n_val], rest[n_val:]
    return {name: np.flatnonzero(idx["lake_id"].isin(set(ids)).to_numpy())
            for name, ids in (("train", train), ("val", val), ("holdout", hold))} | {
        "lakes": {"train": sorted(train.tolist()), "val": sorted(val.tolist()), "holdout": sorted(hold.tolist())}}


def tensors(raw: np.ndarray, mask: np.ndarray, rain_mu: float, rain_sd: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Model input (N, 5, 12), target (N, 4, 12) and loss mask (N, 4, 12)."""
    y = raw.copy()
    y[:, 1] = (y[:, 1] - rain_mu) / rain_sd
    m = np.ones_like(y, dtype="float32")
    m[:, 2] = m[:, 3] = mask
    y_filled = np.nan_to_num(y, nan=0.0)
    x = np.concatenate([y_filled, mask[:, None, :].astype("float32")], axis=1)
    return x.astype("float32"), y_filled.astype("float32"), m


# ---------------------------------------------------------------- model
class AutoEncoder(nn.Module):
    """Small 1D-CNN autoencoder: 12 months x n_in channels -> latent -> 12 months x n_out channels
    (5 -> 4 here: 4 data channels + the S2 mask in, 4 data channels out)."""

    def __init__(self, latent: int, width: int, n_in: int = 5, n_out: int = 4) -> None:
        super().__init__()
        conv = lambda i, o: nn.Conv1d(i, o, 3, padding=1, padding_mode="replicate")  # noqa: E731
        self.enc = nn.Sequential(conv(n_in, width), nn.ReLU(), conv(width, width), nn.ReLU(), conv(width, 8), nn.ReLU(),
                                 nn.Flatten(), nn.Linear(8 * 12, latent))
        self.dec_in = nn.Linear(latent, 8 * 12)
        self.dec = nn.Sequential(nn.ReLU(), conv(8, width), nn.ReLU(), conv(width, n_out))

    def encode(self, x: torch.Tensor) -> torch.Tensor:
        return self.enc(x)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        z = self.enc(x)
        return self.dec(self.dec_in(z).view(-1, 8, 12)), z


def masked_mse(pred: torch.Tensor, y: torch.Tensor, m: torch.Tensor) -> torch.Tensor:
    """Mean squared error over observed values only."""
    return ((pred - y) ** 2 * m).sum() / m.sum()


def set_seed(seed: int) -> None:
    """Python, NumPy and torch seeds; deterministic algorithms."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)


def train(seed: int, x: np.ndarray, y: np.ndarray, m: np.ndarray, sp: dict, cfg: Config) -> tuple[AutoEncoder, dict]:
    """Adam, early stopping on validation-lake masked MSE; returns the best model and its curves."""
    set_seed(seed)
    model = AutoEncoder(cfg.latent, cfg.width, x.shape[1], y.shape[1])
    opt =torch.optim.Adam(model.parameters(), lr=cfg.lr)
    t = lambda a, i: torch.from_numpy(a[i])  # noqa: E731
    xt, yt, mt = t(x, sp["train"]), t(y, sp["train"]), t(m, sp["train"])
    xv, yv, mv = t(x, sp["val"]), t(y, sp["val"]), t(m, sp["val"])
    g = torch.Generator().manual_seed(seed)
    best, best_state, wait, curve = np.inf, None, 0, {"train": [], "val": []}
    for epoch in range(cfg.max_epochs):
        model.train()
        perm = torch.randperm(len(xt), generator=g)
        tot = 0.0
        for i in range(0, len(xt), cfg.batch):
            b = perm[i:i + cfg.batch]
            opt.zero_grad()
            loss = masked_mse(model(xt[b])[0], yt[b], mt[b])
            loss.backward()
            opt.step()
            tot += loss.item() * len(b)
        model.eval()
        with torch.no_grad():
            vl = float(masked_mse(model(xv)[0], yv, mv))
        curve["train"].append(tot / len(xt))
        curve["val"].append(vl)
        if vl < best - 1e-6:
            best, wait = vl, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            wait += 1
            if wait >= cfg.patience:
                break
    model.load_state_dict(best_state)
    curve.update(best_val=best, epochs=len(curve["val"]), best_epoch=int(np.argmin(curve["val"])) + 1)
    return model, curve


def channel_errors(pred: np.ndarray, y: np.ndarray, m: np.ndarray, channels: list[str] = CHANNELS) -> dict:
    """Masked MSE overall and per channel."""
    out = {"all": float(((pred - y) ** 2 * m).sum() / m.sum())}
    for c, name in enumerate(channels):
        out[name] = float(((pred[:, c] - y[:, c]) ** 2 * m[:, c]).sum() / m[:, c].sum())
    return out


# ---------------------------------------------------------------- PCA baseline
def pca_baseline(y: np.ndarray, m: np.ndarray, sp: dict, cfg: Config) -> tuple[np.ndarray, dict]:
    """EM-PCA (4 components) on training lakes; masked least-squares projection for every sample.

    Missing values in training are filled iteratively with the PCA reconstruction (EM-PCA), starting
    from training column means. Any sample (training or held-out) is then projected using only its
    observed entries: z = argmin || M (x - mu - z W) ||^2, so unobserved values never act as data.
    """
    flat, fm = y.reshape(len(y), -1).astype("float64"), m.reshape(len(m), -1).astype(bool)
    tr = flat[sp["train"]].copy()
    trm = fm[sp["train"]]
    col_mean = np.nanmean(np.where(trm, tr, np.nan), axis=0)
    tr[~trm] = np.take(col_mean, np.nonzero(~trm)[1])
    for _ in range(cfg.pca_em_iters):
        pca = PCA(cfg.latent, random_state=0).fit(tr)
        rec = pca.inverse_transform(pca.transform(tr))
        tr[~trm] = rec[~trm]
    mu, w = pca.mean_, pca.components_
    out = np.empty_like(flat)
    for i in range(len(flat)):
        o = fm[i]
        z, *_ = np.linalg.lstsq(w[:, o].T, flat[i, o] - mu[o], rcond=None)
        out[i] = mu + z @ w
    return out.reshape(y.shape), {"explained_variance_ratio_train": pca.explained_variance_ratio_.round(4).tolist()}


# ---------------------------------------------------------------- clustering and naming
def choose_k(z: np.ndarray, cfg: Config, seed: int) -> tuple[int, list]:
    """Silhouette per k; largest, or a smaller k within the parsimony margin (as in step 04)."""
    sil = [(k, float(silhouette_score(z, KMeans(k, n_init=20, random_state=seed).fit_predict(z)))) for k in cfg.k_range]
    best = max(s for _, s in sil)
    return min(k for k, s in sil if s >= best - cfg.k_parsimony), sil


def name_clusters(labels: np.ndarray, raw: np.ndarray, cfg: Config) -> dict[int, str]:
    """Names from each cluster's average curves only (declared thresholds; unique)."""
    rules, names = cfg.name_rules, {}
    for c in np.unique(labels):
        s1 = raw[labels == c, 0].mean(axis=0)
        ndvi = np.nanmean(raw[labels == c, 3]) if np.isfinite(raw[labels == c, 3]).any() else np.nan
        level = s1.mean()
        base = ("persistent water" if level >= rules["persistent"] else
                "partial water" if level >= rules["partial"] else "low water")
        if s1.max() - s1.min() >= rules["seasonal_range"]:
            base += ", seasonal"
        if np.isfinite(ndvi) and ndvi >= rules["vegetated_ndvi"]:
            base += ", vegetated"
        names[int(c)] = base
    dup = pd.Series(names).duplicated(keep=False)
    for c in [k for k, d in dup.items() if d]:
        names[c] = f"{names[c]} (S1 mean {raw[labels == c, 0].mean():.2f})"
    return names


def lake_mode(idx: pd.DataFrame, col: str) -> pd.Series:
    """Most common type per lake; ties broken by the most recent water year."""
    def pick(g: pd.DataFrame) -> str:
        counts = g[col].value_counts()
        top = counts[counts == counts.max()].index
        return g[g[col].isin(top)].sort_values("water_year").iloc[-1][col]
    return idx.groupby("lake_id")[[col, "water_year"]].apply(pick)


# ---------------------------------------------------------------- main
def main(cfg: Config) -> None:
    """Data -> split -> 5-seed training -> PCA baseline -> embedding clusters -> comparisons -> figures."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(4)
    idx, raw, s2mask = samples()
    sp = split_lakes(idx, cfg)
    rain_tr = raw[sp["train"], 1]
    rain_mu, rain_sd = float(rain_tr.mean()), float(rain_tr.std())
    x, y, m = tensors(raw, s2mask, rain_mu, rain_sd)
    n_params = sum(p.numel() for p in AutoEncoder(cfg.latent, cfg.width).parameters())
    log.info("Samples: %d lake-years from %d lakes | train %d / val %d / held-out %d samples | params %d",
             len(idx), idx["lake_id"].nunique(), len(sp["train"]), len(sp["val"]), len(sp["holdout"]), n_params)

    models, curves, cnn_err = {}, {}, []
    for seed in cfg.seeds:
        model, curve = train(seed, x, y, m, sp, cfg)
        model.eval()
        with torch.no_grad():
            pred = model(torch.from_numpy(x))[0].numpy()
        err = channel_errors(pred[sp["holdout"]], y[sp["holdout"]], m[sp["holdout"]])
        models[seed], curves[seed] = model, curve
        cnn_err.append({"seed": seed, **err, "best_val": curve["best_val"], "epochs": curve["epochs"]})
        log.info("seed %d: held-out masked MSE %.5f (val %.5f, %d epochs)", seed, err["all"], curve["best_val"], curve["epochs"])
    cnn_err = pd.DataFrame(cnn_err)
    pca_rec, pca_info = pca_baseline(y, m, sp, cfg)
    pca_err = channel_errors(pca_rec[sp["holdout"]], y[sp["holdout"]], m[sp["holdout"]])
    comp = pd.DataFrame([{"model": "CNN autoencoder (5 seeds)", **{k: f"{cnn_err[k].mean():.5f} +/- {cnn_err[k].std():.5f}"
                                                                 for k in ["all", *CHANNELS]}},
                         {"model": "PCA, 4 components (deterministic)", **{k: f"{pca_err[k]:.5f}" for k in ["all", *CHANNELS]}}])
    cnn_err.to_csv(OUT / "cnn_seed_errors.csv", index=False)
    comp.to_csv(OUT / "reconstruction_comparison.csv", index=False)
    beats = bool(cnn_err["all"].mean() + cnn_err["all"].std() < pca_err["all"])

    # Embedding with the best-validation seed; stability across all seeds.
    main_seed = int(cnn_err.loc[cnn_err["best_val"].idxmin(), "seed"])
    def embed(model: AutoEncoder) -> np.ndarray:
        with torch.no_grad():
            z = model.encode(torch.from_numpy(x)).numpy()
        return (z - z.mean(0)) / z.std(0)
    z = embed(models[main_seed])
    k, sil = choose_k(z, cfg, main_seed)
    km = KMeans(k, n_init=50, random_state=main_seed).fit(z)
    bic = [(n, float(GaussianMixture(n, n_init=5, random_state=main_seed).fit(z).bic(z))) for n in cfg.gmm_range]
    n_gmm = min(bic, key=lambda t: t[1])[0]
    gmm = GaussianMixture(n_gmm, n_init=10, random_state=main_seed).fit(z)
    km_names, gmm_names = name_clusters(km.labels_, raw, cfg), name_clusters(gmm.predict(z), raw, cfg)
    idx["cnn_kmeans"] = [km_names[c] for c in km.labels_]
    idx["cnn_gmm"] = [gmm_names[c] for c in gmm.predict(z)]
    stab_km = [adjusted_rand_score(KMeans(k, n_init=20, random_state=0).fit_predict(embed(models[a])),
                                   KMeans(k, n_init=20, random_state=0).fit_predict(embed(models[b])))
               for a, b in combinations(cfg.seeds, 2)]
    stab_gmm = [adjusted_rand_score(GaussianMixture(n_gmm, n_init=5, random_state=0).fit(embed(models[a])).predict(embed(models[a])),
                                    GaussianMixture(n_gmm, n_init=5, random_state=0).fit(embed(models[b])).predict(embed(models[b])))
                for a, b in combinations(cfg.seeds, 2)]

    # Comparisons with the rule and the original k-means.
    yc = pd.read_csv(YEAR_CLASSES_CSV)[["lake_id", "water_year", "rule_class", "kmeans_original"]]
    idx = idx.merge(yc, on=["lake_id", "water_year"], how="left")
    lc = pd.read_csv(LAKE_CLASSES_CSV)[["lake_id", "final_class", "kmeans_original"]].rename(
        columns={"kmeans_original": "kmeans_original_lake"})
    lake = pd.DataFrame({"cnn_kmeans": lake_mode(idx, "cnn_kmeans"), "cnn_gmm": lake_mode(idx, "cnn_gmm")}).reset_index()
    lake = lake.merge(lc, on="lake_id", how="left")
    def ari(a: pd.Series, b: pd.Series) -> float:
        ok = a.notna() & b.notna()
        return float(adjusted_rand_score(a[ok], b[ok]))
    agreement = {
        "lake_level": {f"{a}_vs_{b}": ari(lake[a], lake[b]) for a in ("cnn_kmeans", "cnn_gmm")
                       for b in ("final_class", "kmeans_original_lake")},
        "lake_year_level": {f"{a}_vs_{b}": ari(idx[a], idx[b]) for a in ("cnn_kmeans", "cnn_gmm")
                            for b in ("rule_class", "kmeans_original")}}
    crosstab = pd.crosstab(lake["final_class"], lake["cnn_kmeans"])
    idx.to_csv(OUT / "lake_year_embedding.csv", index=False)
    lake.to_csv(OUT / "lake_cnn_types.csv", index=False)

    refs = []
    for nm, (lid, from_wy) in REFS.items():
        r = idx[(idx["lake_id"] == lid) & ((idx["water_year"] >= from_wy) if from_wy else True)]
        for _, row in r.iterrows():
            refs.append({"ref": nm, "water_year": row["water_year"], "rule_class": row["rule_class"],
                         "cnn_kmeans": row["cnn_kmeans"], "cnn_gmm": row["cnn_gmm"]})
    refs = pd.DataFrame(refs)
    refs.to_csv(OUT / "reference_placement.csv", index=False)

    figures(idx, raw, x, y, m, z, km.labels_, km_names, models[main_seed], pca_rec, cnn_err, pca_err, curves)
    xy2 = PCA(2, random_state=0).fit_transform(z)
    idx["x2"], idx["y2"] = xy2[:, 0], xy2[:, 1]
    lake_z = pd.DataFrame(z, index=idx["lake_id"]).groupby(level=0).mean()
    lake_xy = idx.groupby("lake_id")[["x2", "y2"]].mean()
    web = {"description": "EXPLORATORY: each lake's mean position in the CNN autoencoder latent space (2D PCA view), "
                          "its CNN type (most common over its years) and the 5 lakes with the most similar behaviour "
                          "(nearest in the 4-D latent space).",
           "caveat": "The latent space is dominated by the city-wide rain channel: CNN k-means clusters coincide with "
                     "water years (2018, 2020, 2023 vs the rest), not lake types. Lake positions are averages over years; "
                     "treat 'similar lakes' as weak evidence.", "lakes": {}}
    for lid in lake_z.index:
        d = np.linalg.norm(lake_z.to_numpy() - lake_z.loc[lid].to_numpy(), axis=1)
        nn_ids = [lake_z.index[i] for i in np.argsort(d)[1:6]]
        web["lakes"][lid] = {"x": round(float(lake_xy.loc[lid, "x2"]), 4), "y": round(float(lake_xy.loc[lid, "y2"]), 4),
                             "cnn_type": lake.set_index("lake_id").loc[lid, "cnn_kmeans"],
                             "n_years": int((idx["lake_id"] == lid).sum()), "similar_lakes": nn_ids}
    WEB.mkdir(parents=True, exist_ok=True)
    (WEB / "lake_embedding.json").write_text(json.dumps(web, separators=(",", ":")), encoding="utf-8")

    meta = {"script": "scripts/11_cnn_autoencoder.py", "label": "EXPLORATORY", "config": asdict(cfg),
            "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "versions": {"torch": torch.__version__, "sklearn": sklearn.__version__, "numpy": np.__version__},
            "n_samples": len(idx), "n_lakes": int(idx["lake_id"].nunique()), "split": sp["lakes"],
            "split_samples": {k: int(len(sp[k])) for k in ("train", "val", "holdout")}, "n_params": n_params,
            "rain_norm_train": [rain_mu, rain_sd], "s2_observed_share": float(s2mask.mean()),
            "cnn_holdout_mse": cnn_err.to_dict("records"), "pca_holdout_mse": pca_err, "pca": pca_info,
            "cnn_beats_pca": beats, "main_seed": main_seed, "kmeans_k": k, "silhouette": sil, "gmm_bic": bic,
            "gmm_components": n_gmm, "kmeans_names": km_names, "gmm_names": gmm_names,
            "stability_ari_kmeans": {"mean": float(np.mean(stab_km)), "std": float(np.std(stab_km))},
            "stability_ari_gmm": {"mean": float(np.mean(stab_gmm)), "std": float(np.std(stab_gmm))},
            "agreement_ari": agreement, "loss_curves": {str(s): c for s, c in curves.items()}, "kspcb_used": False}
    (OUT / "run_meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    with pd.option_context("display.width", 250, "display.max_columns", 20, "display.max_colwidth", 45):
        print(f"\nSamples {len(idx)} ({idx['lake_id'].nunique()} lakes); params {n_params}; S2 observed {s2mask.mean():.0%}")
        print("\nRECONSTRUCTION (held-out lakes, masked MSE):\n", comp.to_string(index=False))
        print(f"CNN beats PCA (mean + 1 sd below PCA): {beats}")
        print(f"\nk-means k = {k} (silhouette {sil}); GMM {n_gmm} (BIC); names {km_names} | {gmm_names}")
        print(f"Stability ARI across seeds: k-means {np.mean(stab_km):.2f} +/- {np.std(stab_km):.2f}; "
              f"GMM {np.mean(stab_gmm):.2f} +/- {np.std(stab_gmm):.2f}")
        print("\nAGREEMENT (ARI):", json.dumps(agreement, indent=1))
        print("\nLake-level crosstab rule x CNN k-means:\n", crosstab.to_string())
        print("\nREFERENCE PLACEMENT:\n", refs.to_string(index=False))


def figures(idx, raw, x, y, m, z, labels, names, model, pca_rec, cnn_err, pca_err, curves, out: Path = OUT,
            channels: list[str] = CHANNELS, rec_channels: tuple = ((0, "S1 water"), (2, "S2 water")),
            ylim: tuple | None = (-0.05, 1.05), tag: str = "EXPLORATORY") -> None:
    """Latent view, reconstructions, cluster curves, error comparison, loss curves (raw = original 4 channels)."""
    xy2 = PCA(2, random_state=0).fit_transform(z)
    fig, ax = plt.subplots(figsize=(8, 7))
    for cls, col in CLASS_COLORS.items():
        sel = (idx["rule_class"] == cls).to_numpy()
        ax.scatter(xy2[sel, 0], xy2[sel, 1], s=9, color=col, alpha=0.5, label=f"{cls} (yearly rule class)")
    for nm, (lid, from_wy) in REFS.items():
        sel = ((idx["lake_id"] == lid) & ((idx["water_year"] >= from_wy) if from_wy else True)).to_numpy()
        ax.scatter(xy2[sel, 0], xy2[sel, 1], s=45, facecolors="none", edgecolors="#222222", linewidths=1)
        for (px, py), wy in zip(xy2[sel], idx.loc[sel, "water_year"]):
            ax.annotate(f"{nm[:3]} {wy}", (px, py), xytext=(3, 3), textcoords="offset points", fontsize=6.5)
    ax.set_xlabel("Latent PC1")
    ax.set_ylabel("Latent PC2")
    ax.set_title(f"{tag}: CNN autoencoder latent space (2D PCA of 4-D latents), lake-years by rule class", fontsize=9)
    ax.legend(fontsize=7, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "latent_space.png", dpi=180)
    plt.close(fig)

    with torch.no_grad():
        cnn_rec = model(torch.from_numpy(x))[0].numpy()
    picks = [("Jakkur", "L006", 2023), ("Nayandahalli", "L114", 2023), ("Bellandur", "L001", 2017), ("Varthur", "L002", 2017)]
    fig, axes = plt.subplots(2, 4, figsize=(15, 6), sharex=True)
    for j, (nm, lid, wy) in enumerate(picks):
        hits = np.flatnonzero(((idx["lake_id"] == lid) & (idx["water_year"] == wy)).to_numpy())
        for r, (c, lab) in enumerate(rec_channels):
            ax = axes[r, j]
            if len(hits):
                i = int(hits[0])
                obs = np.where(m[i, c] > 0, y[i, c], np.nan)
                ax.plot(range(12), obs, "o-", color="#222222", lw=1.5, ms=3, label="observed")
                ax.plot(range(12), cnn_rec[i, c], color="#2a78d6", lw=1.5, label="CNN")
                ax.plot(range(12), pca_rec[i, c], color="#eb6834", lw=1.5, ls="--", label="PCA")
            ax.set_title(f"{nm} WY{wy}: {lab}", fontsize=8)
            if ylim:
                ax.set_ylim(*ylim)
            ax.set_xticks(range(12), MONTH_LABELS, fontsize=7)
            ax.spines[["top", "right"]].set_visible(False)
    axes[0, 0].legend(fontsize=7, frameon=False)
    fig.suptitle(f"{tag}: observed vs reconstructed curves (CNN best seed, PCA); S2 missing before 2019", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "reconstructions_reference.png", dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    palette = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
    for c in np.unique(labels):
        sel = labels == c
        axes[0].plot(range(12), raw[sel, 0].mean(0), color=palette[c % 6], lw=2, marker="o", ms=3,
                     label=f"{names[int(c)]} (n = {sel.sum()})")
        axes[1].plot(range(12), np.nanmean(raw[sel, 3], axis=0), color=palette[c % 6], lw=2, marker="o", ms=3)
    for ax, lab in zip(axes, ("Mean S1 water fraction", "Mean S2 NDVI (observed months)")):
        ax.set_xticks(range(12), MONTH_LABELS)
        ax.set_ylabel(lab)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].legend(fontsize=7, frameon=False)
    fig.suptitle(f"{tag}: average curves per CNN k-means cluster (water year June-May)", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "cluster_curves.png", dpi=170)
    plt.close(fig)

    keys = ["all", *channels]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    pos = np.arange(len(keys))
    ax.bar(pos - 0.2, [cnn_err[k].mean() for k in keys], 0.4, yerr=[cnn_err[k].std() for k in keys],
           color="#2a78d6", label="CNN autoencoder (mean +/- sd, 5 seeds)", capsize=3)
    ax.bar(pos + 0.2, [pca_err[k] for k in keys], 0.4, color="#eb6834", label="PCA, 4 components")
    ax.set_xticks(pos, keys)
    ax.set_ylabel("Masked MSE on held-out lakes")
    ax.legend(fontsize=8, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_title(f"{tag}: reconstruction error on held-out lakes (lower is better)", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "reconstruction_error_cnn_vs_pca.png", dpi=170)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4.5))
    for s, cv in curves.items():
        ax.plot(cv["train"], color="#2a78d6", alpha=0.5, lw=1, label="train" if s == 0 else None)
        ax.plot(cv["val"], color="#eb6834", alpha=0.7, lw=1, label="validation lakes" if s == 0 else None)
    ax.set_yscale("log")
    ax.set_xlabel("Epoch")
    ax.set_ylabel("Masked MSE")
    ax.legend(fontsize=8, frameon=False)
    ax.set_title("Loss curves, 5 seeds (early stopping on validation lakes)", fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "loss_curves.png", dpi=170)
    plt.close(fig)


if __name__ == "__main__":
    main(Config())
