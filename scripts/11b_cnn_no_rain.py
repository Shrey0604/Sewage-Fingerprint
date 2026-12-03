"""Step 11b: POST-HOC rerun of the step-11 CNN autoencoder (requested after seeing that the step-11
latent space is dominated by the city-wide rain channel). The step-11 result stays the main
declared result. No KSPCB, no labels in training.

Everything is identical to step 11 (samples, lake split, seeds, architecture apart from the channel
count, optimiser, early stopping, EM-PCA baseline, k-means / GMM selection, naming, figures) except
the input channels:
  A  rain channel dropped: S1 water, S2 water, S2 NDVI + S2 mask in (4), 3 channels out.
  B  all 4 channels kept, but each water year's city-wide mean curve (per channel and month, over
     TRAINING lakes only, observed S2 values only) is subtracted first, so only lake-specific
     deviations remain; the rain deviation is then standardised with training statistics as in 11.
Cluster names still come from each cluster's ORIGINAL (absolute) S1 and NDVI curves.

Decision rule, declared before running: a version "clearly recovers lake types" only if its
k-means clusters reach ALL of: lake-level ARI with the rule (final_class) >= 0.5; lake-year ARI with
water year < 0.1; stability ARI across seeds >= 0.6. Only then may it replace
outputs/web/lake_embedding.json (caveat kept either way).

ARI with lake identity is near 0 whenever there are far fewer clusters than lakes, so the share of a
lake's years in its most common cluster is also reported, against a label-permutation null.

Run from the project root (after step 11):
    .venv\\Scripts\\python.exe scripts\\11b_cnn_no_rain.py A
    .venv\\Scripts\\python.exe scripts\\11b_cnn_no_rain.py B
    .venv\\Scripts\\python.exe scripts\\11b_cnn_no_rain.py summary
Outputs: outputs/cnn_posthoc/version_A/*, version_B/*, comparison.csv, summary.json
"""
from __future__ import annotations

import importlib
import json
import logging
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from itertools import combinations

import numpy as np
import pandas as pd
import sklearn
import torch
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import adjusted_rand_score
from sklearn.mixture import GaussianMixture

ae = importlib.import_module("11_cnn_autoencoder")

ROOT = ae.ROOT
OUT = ROOT / "outputs" / "cnn_posthoc"
WEB = ae.WEB
LABEL = "POST-HOC (after step 11)"
VERSIONS = {
    "A": {"channels": ["s1_water", "s2_water", "s2_ndvi"], "desc": "rain channel dropped"},
    "B": {"channels": ["s1_water_dev", "rain_dev_z", "s2_water_dev", "s2_ndvi_dev"],
          "desc": "each water year's city-wide (training-lake) mean curve subtracted from every channel"},
}
THRESHOLDS = {"lake_ari_rule_min": 0.5, "year_ari_water_year_max": 0.1, "stability_min": 0.6}
N_NULL = 200

log = logging.getLogger("11b_posthoc")


def tensors_a(raw: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """Version A: input (N, 4, 12) = S1, S2 water, NDVI, mask; target (N, 3, 12)."""
    y = raw[:, [0, 2, 3]].copy()
    m = np.ones_like(y, dtype="float32")
    m[:, 1] = m[:, 2] = mask
    y = np.nan_to_num(y, nan=0.0)
    x = np.concatenate([y, mask[:, None, :].astype("float32")], axis=1)
    return x.astype("float32"), y.astype("float32"), m, {}


def tensors_b(raw: np.ndarray, mask: np.ndarray, idx: pd.DataFrame, train: np.ndarray) -> tuple:
    """Version B: subtract the per-water-year, per-month mean over training lakes from every channel."""
    y = raw.copy()
    wy = idx["water_year"].to_numpy()
    is_train = np.zeros(len(y), bool)
    is_train[train] = True
    dropped = 0
    year_means = {}
    for year in np.unique(wy):
        sel = wy == year
        mu = np.nanmean(np.where(is_train[sel, None, None], raw[sel], np.nan), axis=0)  # (4, 12)
        year_means[int(year)] = np.round(mu, 5).tolist()
        y[sel] = raw[sel] - mu
        lost = sel[:, None] & np.isnan(mu[2])[None, :] & mask  # observed S2 but no training mean
        dropped += int(lost.sum())
        mask = mask & ~lost
    rain_tr = y[train, 1]
    rain_mu, rain_sd = float(rain_tr.mean()), float(rain_tr.std())
    y[:, 1] = (y[:, 1] - rain_mu) / rain_sd
    m = np.ones_like(y, dtype="float32")
    m[:, 2] = m[:, 3] = mask
    y = np.nan_to_num(y, nan=0.0)
    x = np.concatenate([y, mask[:, None, :].astype("float32")], axis=1)
    info = {"rain_dev_norm_train": [rain_mu, rain_sd], "s2_months_dropped_no_train_mean": dropped,
            "year_means_train_lakes": year_means}
    return x.astype("float32"), y.astype("float32"), m, info


def ari(a: pd.Series, b: pd.Series) -> float:
    """ARI over rows where both labels exist."""
    ok = a.notna() & b.notna()
    return float(adjusted_rand_score(a[ok], b[ok]))


def lake_consistency(lakes: np.ndarray, labels: np.ndarray, rng: np.random.Generator) -> dict:
    """Mean share of a lake's years in its most common cluster, observed vs label-permutation null."""
    def stat(lab: np.ndarray) -> float:
        df = pd.DataFrame({"l": lakes, "c": lab})
        return float(df.groupby("l")["c"].agg(lambda s: s.value_counts().iloc[0] / len(s)).mean())
    obs = stat(labels)
    null = np.array([stat(rng.permutation(labels)) for _ in range(N_NULL)])
    return {"observed": obs, "null_mean": float(null.mean()), "null_p95": float(np.percentile(null, 95)),
            "p_perm": float((1 + np.sum(null >= obs)) / (1 + N_NULL))}


def cluster_metrics(idx: pd.DataFrame, lake: pd.DataFrame, rng: np.random.Generator) -> dict:
    """ARI with lake identity, water year, the rule; lake-level ARI with the rule; within-lake consistency."""
    out = {}
    for col in ("cnn_kmeans", "cnn_gmm"):
        codes = pd.factorize(idx[col])[0]
        out[col] = {"n_clusters": int(idx[col].nunique()),
                    "year_ari_lake_id": ari(idx[col], idx["lake_id"]),
                    "year_ari_water_year": ari(idx[col], idx["water_year"].astype(str)),
                    "year_ari_rule_class": ari(idx[col], idx["rule_class"]),
                    "lake_ari_final_class": ari(lake[col], lake["final_class"]),
                    "lake_consistency": lake_consistency(idx["lake_id"].to_numpy(), codes, rng)}
    return out


def run(version: str, cfg) -> None:
    """Train 5 seeds, PCA baseline, clusters, comparisons, figures for one version."""
    out = OUT / f"version_{version}"
    out.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(4)
    channels = VERSIONS[version]["channels"]
    idx, raw, s2mask = ae.samples()
    sp = ae.split_lakes(idx, cfg)
    x, y, m, info = tensors_a(raw, s2mask) if version == "A" else tensors_b(raw, s2mask, idx, sp["train"])
    n_params = sum(p.numel() for p in ae.AutoEncoder(cfg.latent, cfg.width, x.shape[1], y.shape[1]).parameters())
    log.info("%s version %s (%s): %d lake-years, train %d / val %d / held-out %d, params %d", LABEL, version,
             VERSIONS[version]["desc"], len(idx), len(sp["train"]), len(sp["val"]), len(sp["holdout"]), n_params)

    models, curves, cnn_err = {}, {}, []
    for seed in cfg.seeds:
        model, curve = ae.train(seed, x, y, m, sp, cfg)
        model.eval()
        with torch.no_grad():
            pred = model(torch.from_numpy(x))[0].numpy()
        err = ae.channel_errors(pred[sp["holdout"]], y[sp["holdout"]], m[sp["holdout"]], channels)
        models[seed], curves[seed] = model, curve
        cnn_err.append({"seed": seed, **err, "best_val": curve["best_val"], "epochs": curve["epochs"]})
        log.info("seed %d: held-out masked MSE %.5f (val %.5f, %d epochs)", seed, err["all"], curve["best_val"], curve["epochs"])
    cnn_err = pd.DataFrame(cnn_err)
    pca_rec, pca_info = ae.pca_baseline(y, m, sp, cfg)
    pca_err = ae.channel_errors(pca_rec[sp["holdout"]], y[sp["holdout"]], m[sp["holdout"]], channels)
    keys = ["all", *channels]
    comp = pd.DataFrame([{"model": "CNN autoencoder (5 seeds)", **{k: f"{cnn_err[k].mean():.5f} +/- {cnn_err[k].std():.5f}" for k in keys}},
                         {"model": "PCA, 4 components (deterministic)", **{k: f"{pca_err[k]:.5f}" for k in keys}}])
    cnn_err.to_csv(out / "cnn_seed_errors.csv", index=False)
    comp.to_csv(out / "reconstruction_comparison.csv", index=False)
    beats = bool(cnn_err["all"].mean() + cnn_err["all"].std() < pca_err["all"])

    main_seed = int(cnn_err.loc[cnn_err["best_val"].idxmin(), "seed"])
    def embed(model) -> np.ndarray:
        with torch.no_grad():
            z = model.encode(torch.from_numpy(x)).numpy()
        return (z - z.mean(0)) / z.std(0)
    z = embed(models[main_seed])
    k, sil = ae.choose_k(z, cfg, main_seed)
    km = KMeans(k, n_init=50, random_state=main_seed).fit(z)
    bic = [(n, float(GaussianMixture(n, n_init=5, random_state=main_seed).fit(z).bic(z))) for n in cfg.gmm_range]
    n_gmm = min(bic, key=lambda t: t[1])[0]
    gmm = GaussianMixture(n_gmm, n_init=10, random_state=main_seed).fit(z)
    km_names, gmm_names = ae.name_clusters(km.labels_, raw, cfg), ae.name_clusters(gmm.predict(z), raw, cfg)
    idx["cnn_kmeans"] = [km_names[c] for c in km.labels_]
    idx["cnn_gmm"] = [gmm_names[c] for c in gmm.predict(z)]
    stab_km = [adjusted_rand_score(KMeans(k, n_init=20, random_state=0).fit_predict(embed(models[a])),
                                   KMeans(k, n_init=20, random_state=0).fit_predict(embed(models[b])))
               for a, b in combinations(cfg.seeds, 2)]
    stab_gmm = [adjusted_rand_score(GaussianMixture(n_gmm, n_init=5, random_state=0).fit(embed(models[a])).predict(embed(models[a])),
                                    GaussianMixture(n_gmm, n_init=5, random_state=0).fit(embed(models[b])).predict(embed(models[b])))
                for a, b in combinations(cfg.seeds, 2)]

    yc = pd.read_csv(ae.YEAR_CLASSES_CSV)[["lake_id", "water_year", "rule_class", "kmeans_original"]]
    idx = idx.merge(yc, on=["lake_id", "water_year"], how="left")
    lc = pd.read_csv(ae.LAKE_CLASSES_CSV)[["lake_id", "final_class", "kmeans_original"]].rename(
        columns={"kmeans_original": "kmeans_original_lake"})
    lake = pd.DataFrame({"cnn_kmeans": ae.lake_mode(idx, "cnn_kmeans"), "cnn_gmm": ae.lake_mode(idx, "cnn_gmm")}).reset_index()
    lake = lake.merge(lc, on="lake_id", how="left")
    metrics = cluster_metrics(idx, lake, np.random.default_rng(cfg.split_seed))
    metrics["cnn_kmeans"]["stability_ari"] = {"mean": float(np.mean(stab_km)), "std": float(np.std(stab_km))}
    metrics["cnn_gmm"]["stability_ari"] = {"mean": float(np.mean(stab_gmm)), "std": float(np.std(stab_gmm))}
    crosstab = pd.crosstab(lake["final_class"], lake["cnn_kmeans"])
    year_tab = pd.crosstab(idx["water_year"], idx["cnn_kmeans"])
    idx.to_csv(out / "lake_year_embedding.csv", index=False)
    lake.to_csv(out / "lake_cnn_types.csv", index=False)
    crosstab.to_csv(out / "crosstab_rule_vs_kmeans.csv")
    year_tab.to_csv(out / "crosstab_water_year_vs_kmeans.csv")

    refs = []
    for nm, (lid, from_wy) in ae.REFS.items():
        r = idx[(idx["lake_id"] == lid) & ((idx["water_year"] >= from_wy) if from_wy else True)]
        for _, row in r.iterrows():
            refs.append({"ref": nm, "water_year": row["water_year"], "rule_class": row["rule_class"],
                         "cnn_kmeans": row["cnn_kmeans"], "cnn_gmm": row["cnn_gmm"]})
    refs = pd.DataFrame(refs)
    refs.to_csv(out / "reference_placement.csv", index=False)

    rec_channels = ((0, "S1 water"), (1, "S2 water")) if version == "A" else ((0, "S1 water deviation"), (2, "S2 water deviation"))
    ae.figures(idx, raw, x, y, m, z, km.labels_, km_names, models[main_seed], pca_rec, cnn_err, pca_err, curves,
               out=out, channels=channels, rec_channels=rec_channels, ylim=(-0.05, 1.05) if version == "A" else None,
               tag=f"{LABEL}, version {version}")
    xy2 = PCA(2, random_state=0).fit_transform(z)
    idx[["x2", "y2"]] = xy2
    idx[["lake_id", "water_year", "x2", "y2"]].to_csv(out / "latent_2d.csv", index=False)
    np.save(out / "latent_main_seed.npy", z)

    km_m = metrics["cnn_kmeans"]
    passes = {"lake_ari_rule": km_m["lake_ari_final_class"] >= THRESHOLDS["lake_ari_rule_min"],
              "year_ari_water_year": km_m["year_ari_water_year"] < THRESHOLDS["year_ari_water_year_max"],
              "stability": km_m["stability_ari"]["mean"] >= THRESHOLDS["stability_min"]}
    meta = {"script": "scripts/11b_cnn_no_rain.py", "label": LABEL, "version": version,
            "description": VERSIONS[version]["desc"], "channels": channels, "config": asdict(cfg),
            "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "versions": {"torch": torch.__version__, "sklearn": sklearn.__version__, "numpy": np.__version__},
            "n_samples": len(idx), "n_lakes": int(idx["lake_id"].nunique()), "split": sp["lakes"],
            "split_samples": {kk: int(len(sp[kk])) for kk in ("train", "val", "holdout")}, "n_params": n_params,
            **info, "cnn_holdout_mse": cnn_err.to_dict("records"), "pca_holdout_mse": pca_err, "pca": pca_info,
            "cnn_holdout_mse_mean": float(cnn_err["all"].mean()), "cnn_holdout_mse_std": float(cnn_err["all"].std()),
            "cnn_beats_pca": beats, "main_seed": main_seed, "kmeans_k": k, "silhouette": sil, "gmm_bic": bic,
            "gmm_components": n_gmm, "kmeans_names": km_names, "gmm_names": gmm_names, "metrics": metrics,
            "decision_thresholds": THRESHOLDS, "decision_checks": passes, "recovers_lake_types": all(passes.values()),
            "loss_curves": {str(s): c for s, c in curves.items()}, "kspcb_used": False}
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    with pd.option_context("display.width", 250, "display.max_columns", 20, "display.max_colwidth", 50):
        print(f"\n{LABEL} VERSION {version}: {VERSIONS[version]['desc']}; params {n_params}")
        print("RECONSTRUCTION (held-out lakes, masked MSE):\n", comp.to_string(index=False), f"\nCNN beats PCA: {beats}")
        print(f"k-means k = {k} {km_names}; GMM {n_gmm} components; silhouette {sil}")
        print("METRICS:", json.dumps(metrics, indent=1))
        print("Decision checks:", passes, "-> recovers lake types:", all(passes.values()))
        print("\nLake-level crosstab rule x CNN k-means:\n", crosstab.to_string())
        print("\nWater year x CNN k-means:\n", year_tab.to_string())
        print("\nREFERENCE PLACEMENT:\n", refs.to_string(index=False))


def original_metrics(cfg) -> dict:
    """The same cluster metrics for the step-11 (declared) result, from its saved outputs."""
    d = ae.OUT
    idx = pd.read_csv(d / "lake_year_embedding.csv")
    lake = pd.read_csv(d / "lake_cnn_types.csv")
    meta = json.loads((d / "run_meta.json").read_text(encoding="utf-8"))
    errs = pd.read_csv(d / "cnn_seed_errors.csv")
    m = cluster_metrics(idx, lake, np.random.default_rng(cfg.split_seed))
    m["cnn_kmeans"]["stability_ari"] = meta["stability_ari_kmeans"]
    m["cnn_gmm"]["stability_ari"] = meta["stability_ari_gmm"]
    return {"metrics": m, "cnn_holdout_mse_mean": float(errs["all"].mean()), "cnn_holdout_mse_std": float(errs["all"].std()),
            "pca_holdout_mse": meta["pca_holdout_mse"], "kmeans_k": meta["kmeans_k"], "gmm_components": meta["gmm_components"],
            "refs": pd.read_csv(d / "reference_placement.csv")}


def summary(cfg) -> None:
    """Side-by-side table of the original and both post-hoc versions; web update only if a version passes."""
    rows, metas = [], {"original (step 11, declared)": original_metrics(cfg)}
    for v in VERSIONS:
        p = OUT / f"version_{v}" / "run_meta.json"
        mm = json.loads(p.read_text(encoding="utf-8"))
        mm["refs"] = pd.read_csv(OUT / f"version_{v}" / "reference_placement.csv")
        metas[f"POST-HOC {v}: {VERSIONS[v]['desc']}"] = mm
    for name, mm in metas.items():
        for algo in ("cnn_kmeans", "cnn_gmm"):
            mt = mm["metrics"][algo]
            rows.append({"run": name, "clustering": algo, "n_clusters": mt["n_clusters"],
                         "cnn_holdout_mse": f"{mm['cnn_holdout_mse_mean']:.4f} +/- {mm['cnn_holdout_mse_std']:.4f}",
                         "pca_holdout_mse": round(mm["pca_holdout_mse"]["all"], 4),
                         "ari_lake_id": round(mt["year_ari_lake_id"], 3), "ari_water_year": round(mt["year_ari_water_year"], 3),
                         "ari_rule_year": round(mt["year_ari_rule_class"], 3), "ari_rule_lake": round(mt["lake_ari_final_class"], 3),
                         "within_lake_consistency": round(mt["lake_consistency"]["observed"], 3),
                         "consistency_null_p95": round(mt["lake_consistency"]["null_p95"], 3),
                         "stability_ari": f"{mt['stability_ari']['mean']:.2f} +/- {mt['stability_ari']['std']:.2f}"})
    comp = pd.DataFrame(rows)
    comp.insert(0, "label", ["declared" if r.startswith("original") else LABEL for r in comp["run"]])
    comp.to_csv(OUT / "comparison.csv", index=False)
    refs = []
    for name, mm in metas.items():
        r = mm["refs"].copy()
        r.insert(0, "run", name.split(":")[0])
        refs.append(r)
    refs = pd.concat(refs)
    refs.to_csv(OUT / "reference_placement_all.csv", index=False)
    winners = [v for v in VERSIONS if json.loads((OUT / f"version_{v}" / "run_meta.json").read_text(encoding="utf-8"))["recovers_lake_types"]]
    summ = {"label": LABEL, "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "decision_thresholds": THRESHOLDS, "versions_recovering_lake_types": winners,
            "web_updated": False, "main_declared_result": "step 11 (outputs/cnn)"}
    if winners:
        best = max(winners, key=lambda v: metas[f"POST-HOC {v}: {VERSIONS[v]['desc']}"]["metrics"]["cnn_kmeans"]["lake_ari_final_class"])
        write_web(best)
        summ.update(web_updated=True, web_version=best)
    (OUT / "summary.json").write_text(json.dumps(summ, indent=2), encoding="utf-8")
    with pd.option_context("display.width", 300, "display.max_columns", 30, "display.max_colwidth", 70):
        print(comp.drop(columns="label").to_string(index=False))
        print("\nREFERENCE PLACEMENT (k-means / GMM cluster per lake-year):")
        print(refs.pivot_table(index=["ref", "water_year"], columns="run", values="cnn_kmeans", aggfunc="first").to_string())
        print("\nVersions recovering lake types:", winners or "none", "| web updated:", summ["web_updated"])


def write_web(version: str) -> None:
    """Replace outputs/web/lake_embedding.json with the given post-hoc version (only called if it passes)."""
    d = OUT / f"version_{version}"
    idx = pd.read_csv(d / "latent_2d.csv")  # same row order as the latents
    lake = pd.read_csv(d / "lake_cnn_types.csv").set_index("lake_id")
    z = np.load(d / "latent_main_seed.npy")
    lake_z = pd.DataFrame(z, index=idx["lake_id"]).groupby(level=0).mean()
    lake_xy = idx.groupby("lake_id")[["x2", "y2"]].mean()
    web = {"description": f"{LABEL} version {version} ({VERSIONS[version]['desc']}): each lake's mean position in the CNN "
                          "autoencoder latent space (2D PCA view), its CNN type (most common over its years) and the 5 "
                          "lakes with the most similar behaviour (nearest in the 4-D latent space).",
           "caveat": "POST-HOC variant, run after the declared step-11 model (with rain) gave clusters that followed rain "
                     "years, not lake types; the declared result is unchanged. This rain-free version recovers only the "
                     "two-way split open water vs low water / dry bed (k = 2); it does not separate weed-covered lakes "
                     "(most fall with low water), and it agrees with the rule about as well as plain k-means on the "
                     "fingerprint features does. Lake positions are averages over years; treat 'similar lakes' as weak "
                     "evidence.",
           "lakes": {}}
    for lid in lake_z.index:
        dist = np.linalg.norm(lake_z.to_numpy() - lake_z.loc[lid].to_numpy(), axis=1)
        web["lakes"][lid] = {"x": round(float(lake_xy.loc[lid, "x2"]), 4), "y": round(float(lake_xy.loc[lid, "y2"]), 4),
                             "cnn_type": lake.loc[lid, "cnn_kmeans"], "n_years": int((idx["lake_id"] == lid).sum()),
                             "similar_lakes": [lake_z.index[i] for i in np.argsort(dist)[1:6]]}
    (WEB / "lake_embedding.json").write_text(json.dumps(web, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    arg = sys.argv[1] if len(sys.argv) > 1 else "summary"
    if arg in VERSIONS:
        run(arg, ae.Config())
    elif arg == "summary":
        summary(ae.Config())
    else:
        raise SystemExit(f"usage: 11b_cnn_no_rain.py A|B|summary (got {arg!r})")
