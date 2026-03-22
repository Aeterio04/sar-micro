"""
agent3_train.py  —  Agent 3: Typology-Level Evidence Analyser
==============================================================

ROLE IN PIPELINE
----------------
Agent 1 produces : {sar_worthy:True, confidence:0.92,
                    typologies:[{typology:"structuring", confidence:0.87}]}
Agent 3 answers  :
  "Given this case's transactions, which typology best describes each
   transaction, what are the quantified anomaly indicators, which
   regulatory thresholds are breached, and what rule-linked risk flags
   are triggered?"

NO LLM. NO BEDROCK. NO AWS. Pure ML.

────────────────────────────────────────────────────────────────
EXACT INPUT (at inference)
────────────────────────────────────────────────────────────────
  case_id        : str      e.g. "CASE-2026-0061"
  txn_df         : pd.DataFrame — transactions for this case
                   Required cols: txn_id, account_id, case_id, txn_date,
                   txn_type, amount, currency, counterparty_name,
                   counterparty_account, counterparty_country, channel,
                   is_high_value, velocity_score
  cust_df        : pd.DataFrame — single row from customers.csv
  acct_df        : pd.DataFrame — single row from accounts.csv
  alrt_df        : pd.DataFrame — alerts for this case from alerts.csv
  agent1_output  : dict — from Agent 1:
                   {sar_worthy:bool, confidence:float,
                    typologies:[{typology:str, confidence:float}]}

────────────────────────────────────────────────────────────────
EXACT OUTPUT
────────────────────────────────────────────────────────────────
  {
    case_id                  : str,
    agent1_typologies        : [str],
    predicted_typology       : str,          dominant typology for this case
    typology_probabilities   : {cls: float}, per-class softmax probabilities

    transactions : [                         one entry per transaction
      {
        txn_id, txn_date, amount, currency,
        txn_type, channel, counterparty_name, counterparty_country,
        predicted_typology   : str,
        typology_confidence  : float,
        typology_probabilities: {cls: float},
        anomaly_indicators : {               QUANTIFIED signals
          amt_case_zscore      : float,      std-deviations from case mean
          velocity_score       : float,
          below_threshold_flag : int,        1 if in CTR structuring band
          round_amt_deviation  : float,      distance from nearest 100K block
          fatf_risk_score      : float,      FATF country risk (0-1)
          time_gap_hrs         : float,      hours since previous txn
          amt_pct_of_case      : float,      fraction of case total
          vel_vs_case_mean     : float,      velocity relative to case avg
        },
        threshold_breaches   : [str],        PMLA/FATF threshold labels
        risk_flags           : [             RULE-LINKED flags
          {rule_id, rule_name, severity, description}
        ],
      }
    ],

    typology_evidence : {                    per detected typology
      <typology> : {
        n_transactions, total_amount, txn_ids,
        avg_typology_confidence,
        threshold_breaches, rule_ids_triggered, has_fatf_exposure,
        key_metrics : {typology-specific stats}
      }
    },

    case_summary : {
      total_transactions, flagged_transactions, pct_flagged,
      primary_typology, total_flagged_amount,
      has_fatf_exposure, has_regulatory_breach,
      rules_triggered, typologies_detected
    }
  }

────────────────────────────────────────────────────────────────
ARCHITECTURE
────────────────────────────────────────────────────────────────
  Step 1  Feature engineering         31 features across 7 groups
  Step 2  MI-based feature selection  threshold = 0.05 vs multi-class label
  Step 3  Case-level stratified split 70/15/15, no transaction-level leakage
  Step 4  Optuna hyperparameter tuning 30 trials, val-set macro-F1 objective
            NOTE: early_stopping_rounds in XGBClassifier constructor
                  (XGBoost 3.x API requirement)
  Step 5  Final XGBoost training      multi:softprob, 6 typology classes
  Step 6  Rule-based extractor        PMLA/FATF threshold checks + risk flags
  Step 7  Inference function          analyse_case()
  Step 8  Demo inference              3 case types

────────────────────────────────────────────────────────────────
RULE IDs — aligned with alerts.csv rule_name column
────────────────────────────────────────────────────────────────
  R-STR-01  THRESHOLD_STRUCTURING        Amount in 900K-1M structuring band
  R-STR-02  CONSISTENT_SUB_THRESHOLD     Case CV < 0.15 on CREDIT txns
  R-HVT-01  HIGH_VELOCITY_WIRE           SWIFT wire with velocity > 0.75
  R-HVT-02  RAPID_OUTBOUND_EXIT          Outbound wire within tight time gap
  R-LYR-01  MULTI_HOP_TRANSFER           Internal or RTGS multi-hop
  R-IWT-01  INTL_WIRE_TRANSFER           Cross-border outbound wire
  R-TBM-01  ROUND_AMOUNT_INTL            Round 100K amount to foreign country
  R-IWT-02  FATF_JURISDICTION_WIRE       Wire to/from FATF risk score > 0.50

────────────────────────────────────────────────────────────────
REFERENCES
────────────────────────────────────────────────────────────────
  [XGBoost]    Chen & Guestrin (2016) KDD — arXiv:1603.02754
  [Optuna]     Akiba et al. (2019)         — arXiv:1907.10902
  [FATF-2005]  FATF Money Laundering Typologies 2004-2005
  [FATF-TBML]  FATF Trade-Based Money Laundering 2006
  [FATF-RECS]  FATF 40 Recommendations 2012 (updated 2023)
  [PMLA]       Prevention of Money Laundering Act 2002 (amended 2023)
  [RBI-KYC]    RBI KYC Master Direction 2016 (updated 2023)
"""

import pandas as pd
import numpy as np
import json
import os
import joblib
import warnings
warnings.filterwarnings('ignore')

from sklearn.model_selection   import train_test_split
from sklearn.preprocessing     import StandardScaler, LabelEncoder
from sklearn.feature_selection import mutual_info_classif
from sklearn.metrics           import (f1_score, classification_report,
                                       balanced_accuracy_score, confusion_matrix)
import xgboost as xgb
import optuna
optuna.logging.set_verbosity(optuna.logging.WARNING)

np.random.seed(42)
os.makedirs('agent3', exist_ok=True)

# ── CONSTANTS ─────────────────────────────────────────────────────────────────
FATF_BLACK = {'IR', 'KP', 'MM', 'YE'}
FATF_GREY  = {'AE', 'PK', 'NG', 'VN', 'ET', 'SD', 'SY'}
FATF_SCORE = {
    'IN':0.10,'GB':0.10,'US':0.10,'SG':0.15,'DE':0.10,
    'AE':0.45,'PK':0.70,'NG':0.70,'VN':0.55,'ET':0.65,
    'IR':0.95,'KP':1.00,'MM':0.90,'YE':0.85,'SD':0.75,'SY':0.80,
}
RISK_ENC = {'LOW':0,'MEDIUM':1,'HIGH':2}

# ── LOAD ──────────────────────────────────────────────────────────────────────
print("=" * 65)
print("AGENT 3: Typology-Level Evidence Analyser")
print("=" * 65)

txn  = pd.read_csv('transactions.csv', parse_dates=['txn_date'])
cust = pd.read_csv('customers.csv')
acct = pd.read_csv('accounts.csv')
alrt = pd.read_csv('alerts.csv')

print(f"\nLoaded: {len(txn):,} txns | {txn['case_id'].nunique()} cases | {len(alrt)} alerts")
print(f"Alert rules: {sorted(alrt['rule_name'].unique())}")

# Ground-truth typology from generation script offsets
case_nums = {c: int(c.split('-')[-1]) for c in txn['case_id'].unique()}

def _typology(case_id: str) -> str:
    n = case_nums[case_id]
    if n <= 60:  return 'clean'
    if n <= 85:  return 'structuring'
    if n <= 105: return 'rapid_movement'
    if n <= 120: return 'layering'
    if n <= 135: return 'tbml'
    if n <= 145: return 'multi'   # structuring + rapid_movement combined
    return 'clean'                # 146-150 non-SAR salary variant

txn['true_typology'] = txn['case_id'].map(_typology)
print(f"\nTypology distribution (transactions):")
for t, n in txn['true_typology'].value_counts().items():
    print(f"  {t:<18}: {n:>4}  ({n/len(txn)*100:.1f}%)")


# ══════════════════════════════════════════════════════════════════════════════
# STEP 1: FEATURE ENGINEERING  (31 features, 7 groups)
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{'='*65}")
print("STEP 1: Feature engineering  (31 features, 7 groups)")
print("="*65)

txn = txn.sort_values(['case_id', 'txn_date']).reset_index(drop=True)
acct_cust = acct.merge(cust, on='customer_id', how='left')
txn = txn.merge(
    acct_cust[['account_id','risk_rating','pep_flag','declared_income','previous_sar_count']],
    on='account_id', how='left'
)

# Case-level normalisation stats
cs = txn.groupby('case_id').agg(
    c_mean=('amount','mean'), c_std=('amount','std'),
    c_tot=('amount','sum'),   c_n=('txn_id','count'),
    c_vel=('velocity_score','mean'),
).reset_index()
cs['c_std'] = cs['c_std'].fillna(0)
txn = txn.merge(cs, on='case_id', how='left')
txn['time_gap_hrs'] = (
    txn.groupby('case_id')['txn_date'].diff().dt.total_seconds().div(3600).fillna(99)
)

vs = txn['velocity_score'].clip(0, 1)

# A: Amount & position
txn['log_amount']        = np.log1p(txn['amount'])
txn['amt_vs_case_mean']  = txn['amount'] / (txn['c_mean'] + 1)
txn['amt_case_zscore']   = (txn['amount'] - txn['c_mean']) / (txn['c_std'] + 1)
txn['amt_pct_of_case']   = txn['amount'] / (txn['c_tot'] + 1)

# B: FATF jurisdiction
txn['is_fatf_black']     = txn['counterparty_country'].isin(FATF_BLACK).astype(int)
txn['is_fatf_grey']      = txn['counterparty_country'].isin(FATF_GREY).astype(int)
txn['country_fatf_score']= txn['counterparty_country'].map(FATF_SCORE).fillna(0.20)
txn['is_cross_border']   = (txn['counterparty_country'] != 'IN').astype(int)

# C: Transaction type and channel
txn['is_wire_out']       = (txn['txn_type'] == 'WIRE_OUT').astype(int)
txn['is_wire_in']        = (txn['txn_type'] == 'WIRE_IN').astype(int)
txn['is_internal']       = (txn['txn_type'] == 'INTERNAL_TRANSFER').astype(int)
txn['is_credit']         = (txn['txn_type'] == 'CREDIT').astype(int)
txn['is_swift']          = (txn['channel'] == 'SWIFT').astype(int)
txn['is_rtgs']           = (txn['channel'] == 'RTGS').astype(int)
txn['is_branch']         = (txn['channel'] == 'BRANCH').astype(int)
txn['wire_out_intl']     = (txn['is_wire_out'] & txn['is_cross_border']).astype(int)
txn['wire_fatf_black']   = (txn['is_wire_out'] & txn['is_fatf_black']).astype(int)

# D: Temporal
txn['log_time_gap_hrs']  = np.log1p(txn['time_gap_hrs'])
txn['is_offhours']       = (
    (txn['txn_date'].dt.hour < 9) | (txn['txn_date'].dt.hour > 18)
).astype(int)

# E: Velocity
txn['velocity_score']    = vs
txn['vel_vs_case_mean']  = vs / (txn['c_vel'] + 0.001)
txn['is_high_vel']       = (vs > 0.75).astype(int)

# F: Typology-specific pattern signals
txn['is_below_threshold'] = ((txn['amount'] >= 900_000) & (txn['amount'] < 1_000_000)).astype(int)
txn['amt_near_10L']       = np.clip(np.abs(txn['amount'] - 950_000) / 50_001, 0, 1)
txn['is_round_100k']      = (txn['amount'] % 100_000 < 1_000).astype(int)
txn['is_round_50k']       = (txn['amount'] % 50_000  <   500).astype(int)
txn['is_high_value_int']  = txn['is_high_value'].astype(int)

# G: Case context + KYC
txn['case_cv']            = txn['c_std'] / (txn['c_mean'] + 1)
txn['log_case_n']         = np.log1p(txn['c_n'])
txn['risk_enc']           = txn['risk_rating'].map(RISK_ENC).fillna(0).astype(int)
txn['prev_sar_flag']      = (txn['previous_sar_count'] > 0).astype(int)

ALL_FEATURES = [
    # A — Amount
    'log_amount','amt_vs_case_mean','amt_case_zscore','amt_pct_of_case',
    # B — Jurisdiction
    'is_fatf_black','is_fatf_grey','country_fatf_score','is_cross_border',
    # C — Type & channel
    'is_wire_out','is_wire_in','is_internal','is_credit',
    'is_swift','is_rtgs','is_branch','wire_out_intl','wire_fatf_black',
    # D — Temporal
    'log_time_gap_hrs','is_offhours',
    # E — Velocity
    'velocity_score','vel_vs_case_mean','is_high_vel',
    # F — Pattern signals
    'is_below_threshold','amt_near_10L','is_round_100k','is_round_50k','is_high_value_int',
    # G — Case context + KYC
    'case_cv','log_case_n','risk_enc','prev_sar_flag',
]
assert len(ALL_FEATURES) == 31, f"Expected 31 features, got {len(ALL_FEATURES)}"
print(f"  Built 31 features: A(4 amount)  B(4 jurisdiction)  C(9 type/channel)")
print(f"                     D(2 temporal)  E(3 velocity)  F(5 pattern)  G(4 case/KYC)")


# ══════════════════════════════════════════════════════════════════════════════
# STEP 2: MUTUAL INFORMATION FEATURE SELECTION
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{'='*65}")
print("STEP 2: MI feature selection  (threshold = 0.05 vs multi-class label)")
print("="*65)

MI_THRESHOLD = 0.05
le    = LabelEncoder()
y_all = le.fit_transform(txn['true_typology'])
mi    = mutual_info_classif(txn[ALL_FEATURES].fillna(0).values, y_all, random_state=42)
mi_df = pd.DataFrame({'feature':ALL_FEATURES,'mi_score':mi}).sort_values('mi_score',ascending=False)

selected = mi_df[mi_df['mi_score'] >= MI_THRESHOLD]['feature'].tolist()
dropped  = mi_df[mi_df['mi_score'] <  MI_THRESHOLD]['feature'].tolist()
LABEL_CLASSES = list(le.classes_)

print(f"\n  {'Feature':<28} {'MI':>8}  Keep")
print(f"  {'-'*42}")
for _, r in mi_df.iterrows():
    keep = 'YES' if r['mi_score'] >= MI_THRESHOLD else 'NO '
    print(f"  {r['feature']:<28} {r['mi_score']:>8.4f}  {keep}")
print(f"\n  Kept: {len(selected)}  Dropped: {len(dropped)}")
if dropped: print(f"  Dropped: {dropped}")
mi_df.to_csv('agent3/agent3_mi_scores.csv', index=False)


# ══════════════════════════════════════════════════════════════════════════════
# STEP 3: CASE-LEVEL STRATIFIED SPLIT  (70 / 15 / 15)
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{'='*65}")
print("STEP 3: Case-level stratified split  (70/15/15)")
print("="*65)

ctdf = txn[['case_id','true_typology']].drop_duplicates('case_id').copy()
ctdf['enc'] = le.transform(ctdf['true_typology'])
c_tv, c_te  = train_test_split(ctdf['case_id'].values, test_size=0.15,
                                random_state=42, stratify=ctdf['enc'].values)
y_tv = ctdf.set_index('case_id').loc[c_tv, 'enc'].values
c_tr, c_vl  = train_test_split(c_tv, test_size=0.15/0.85,
                                random_state=42, stratify=y_tv)

tr_m = txn['case_id'].isin(c_tr)
va_m = txn['case_id'].isin(c_vl)
te_m = txn['case_id'].isin(c_te)

X_tr = txn.loc[tr_m, selected].fillna(0).values
X_va = txn.loc[va_m, selected].fillna(0).values
X_te = txn.loc[te_m, selected].fillna(0).values
y_tr = le.transform(txn.loc[tr_m, 'true_typology'])
y_va = le.transform(txn.loc[va_m, 'true_typology'])
y_te = le.transform(txn.loc[te_m, 'true_typology'])

sc       = StandardScaler()
X_trs    = sc.fit_transform(X_tr)
X_vas    = sc.transform(X_va)
X_tes    = sc.transform(X_te)

print(f"  Cases  — train:{len(c_tr)}  val:{len(c_vl)}  test:{len(c_te)}")
print(f"  Txns   — train:{len(X_tr):,}  val:{len(X_va):,}  test:{len(X_te):,}")
print(f"\n  Class distribution (train):")
for cls, idx in zip(le.classes_, range(len(le.classes_))):
    n = (y_tr == idx).sum()
    print(f"    {cls:<18}: {n:>4}  ({n/len(y_tr)*100:.1f}%)")


# ══════════════════════════════════════════════════════════════════════════════
# STEP 4: OPTUNA HYPERPARAMETER TUNING
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{'='*65}")
print("STEP 4: Optuna hyperparameter tuning  (30 trials, val-set macro-F1)")
print("="*65)

N_TRIALS = 30

def objective(trial: optuna.Trial) -> float:
    params = dict(
        n_estimators          = trial.suggest_int('n_estimators', 50, 500),
        max_depth             = trial.suggest_int('max_depth', 2, 7),
        learning_rate         = trial.suggest_float('learning_rate', 0.01, 0.25, log=True),
        subsample             = trial.suggest_float('subsample', 0.50, 1.00),
        colsample_bytree      = trial.suggest_float('colsample_bytree', 0.40, 1.00),
        min_child_weight      = trial.suggest_int('min_child_weight', 1, 15),
        gamma                 = trial.suggest_float('gamma', 0.0, 3.0),
        reg_alpha             = trial.suggest_float('reg_alpha', 1e-8, 5.0, log=True),
        reg_lambda            = trial.suggest_float('reg_lambda', 1e-8, 5.0, log=True),
        objective             = 'multi:softprob',
        num_class             = len(LABEL_CLASSES),
        eval_metric           = 'mlogloss',
        # FIX: use_label_encoder removed — deprecated since XGBoost 1.6,
        #      silently ignored in XGBoost 2.x/3.x but removed here for
        #      forward compatibility and clean API usage.
        random_state          = 42,
        verbosity             = 0,
        early_stopping_rounds = 15,   # XGBoost 3.x: constructor only
    )
    clf = xgb.XGBClassifier(**params)
    clf.fit(X_trs, y_tr, eval_set=[(X_vas, y_va)], verbose=False)
    return float(f1_score(y_va, clf.predict(X_vas), average='macro', zero_division=0))

study = optuna.create_study(
    direction = 'maximize',
    sampler   = optuna.samplers.TPESampler(seed=42),
    pruner    = optuna.pruners.MedianPruner(n_warmup_steps=5),
)
study.optimize(objective, n_trials=N_TRIALS, show_progress_bar=False)
best_params = study.best_params
best_val_f1 = study.best_value

print(f"\n  Optuna completed ({N_TRIALS} trials)")
print(f"  Best val macro-F1 : {best_val_f1:.4f}")
print(f"  Best parameters   :")
for k, v in best_params.items():
    print(f"    {k:<25}: {v}")

with open('agent3/optuna_study.json', 'w') as f:
    json.dump({
        'n_trials':    N_TRIALS,
        'objective':   'val_set_macro_f1',
        'best_val_f1': round(best_val_f1, 4),
        'best_params': best_params,
        'note':        'early_stopping_rounds in XGBClassifier constructor (XGBoost 3.x)',
        'trials': [
            {'t': t.number, 'v': round(t.value, 4) if t.value else None, 'p': t.params}
            for t in study.trials
        ],
    }, f, indent=2)


# ══════════════════════════════════════════════════════════════════════════════
# STEP 5: FINAL MODEL TRAINING
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{'='*65}")
print("STEP 5: Final training with Optuna best parameters")
print("="*65)

final_params = {
    **best_params,
    'objective':          'multi:softprob',
    'num_class':          len(LABEL_CLASSES),
    'eval_metric':        'mlogloss',
    # FIX: use_label_encoder removed — deprecated since XGBoost 1.6,
    #      silently ignored in XGBoost 2.x/3.x but removed here for
    #      forward compatibility and clean API usage.
    'random_state':       42,
    'verbosity':          0,
    'early_stopping_rounds': 20,
}

model = xgb.XGBClassifier(**final_params)
model.fit(X_trs, y_tr, eval_set=[(X_vas, y_va)], verbose=False)

y_pred  = model.predict(X_tes)
y_proba = model.predict_proba(X_tes)
macro_f1    = f1_score(y_te, y_pred, average='macro',    zero_division=0)
weighted_f1 = f1_score(y_te, y_pred, average='weighted', zero_division=0)
bal_acc     = balanced_accuracy_score(y_te, y_pred)

print(f"\n  Test results:")
print(f"    Macro F1        : {macro_f1:.4f}")
print(f"    Weighted F1     : {weighted_f1:.4f}")
print(f"    Balanced Acc    : {bal_acc:.4f}")
print(f"    Best XGB round  : {model.best_iteration + 1}")

print(f"\n  Per-class report:")
print(classification_report(y_te, y_pred, target_names=LABEL_CLASSES, zero_division=0))

cm = confusion_matrix(y_te, y_pred)
print(f"  Confusion matrix  (rows=actual, cols=predicted):")
print('  ' + ''.join(f"{c[:6]:>9}" for c in LABEL_CLASSES))
for i, cls in enumerate(LABEL_CLASSES):
    print(f"  {cls:<14}" + ''.join(f"{cm[i,j]:>9}" for j in range(len(LABEL_CLASSES))))


# ══════════════════════════════════════════════════════════════════════════════
# STEP 6: FEATURE IMPORTANCE
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{'='*65}")
print("STEP 6: Feature importance  (XGBoost gain)")
print("="*65)

fi_df = pd.DataFrame({'feature':selected, 'gain':model.feature_importances_}).sort_values(
    'gain', ascending=False).reset_index(drop=True)

print(f"\n  {'Rank':<5} {'Feature':<28} {'Gain':>8}  Bar")
print(f"  {'-'*60}")
for rank, row in fi_df.iterrows():
    bar = '█' * int(row['gain'] * 200)
    print(f"  {rank+1:<5} {row['feature']:<28} {row['gain']:>8.4f}  {bar}")

fi_df.to_csv('agent3/agent3_feature_importance.csv', index=False)


# ══════════════════════════════════════════════════════════════════════════════
# STEP 7: RULE-BASED EVIDENCE EXTRACTOR
# ══════════════════════════════════════════════════════════════════════════════

RISK_FLAGS = {
    'structuring': [
        {
            'rule_id':   'R-STR-01',
            'rule_name': 'THRESHOLD_STRUCTURING',
            'severity':  'HIGH',
            'check':     lambda r: r['is_below_threshold'] == 1,
            'desc':      'Amount INR {amount:.0f} in structuring band 900K-1M, '
                         'just below INR 10L CTR threshold  [PMLA Rule 3]',
        },
        {
            'rule_id':   'R-STR-02',
            'rule_name': 'CONSISTENT_SUB_THRESHOLD',
            'severity':  'MEDIUM',
            'check':     lambda r: r['case_cv'] < 0.15 and r['is_credit'] == 1,
            'desc':      'Case amount CV {case_cv:.3f} < 0.15: '
                         'highly consistent sizing pattern across deposits  [FATF-2005 §2.4]',
        },
    ],
    'rapid_movement': [
        {
            'rule_id':   'R-HVT-01',
            'rule_name': 'HIGH_VELOCITY_WIRE',
            'severity':  'HIGH',
            'check':     lambda r: r['velocity_score'] > 0.75 and r['is_swift'] == 1,
            'desc':      'SWIFT wire velocity {velocity_score:.3f} > 0.75: '
                         'rapid international movement  [FATF-2005 §2.2]',
        },
        {
            'rule_id':   'R-HVT-02',
            'rule_name': 'RAPID_OUTBOUND_EXIT',
            'severity':  'HIGH',
            'check':     lambda r: r['is_wire_out'] == 1 and r['log_time_gap_hrs'] < 3.5,
            'desc':      'Outbound wire {time_gap_hrs:.1f}h after prior txn: '
                         'rapid fund exit pattern  [FATF-2005 §4.1]',
        },
    ],
    'layering': [
        {
            'rule_id':   'R-LYR-01',
            'rule_name': 'MULTI_HOP_TRANSFER',
            'severity':  'MEDIUM',
            'check':     lambda r: r['is_internal'] == 1 or (r['is_wire_out'] == 1 and r['is_rtgs'] == 1),
            'desc':      'Internal/RTGS transfer: multi-hop layering movement  [FATF-2005 §3.1]',
        },
        {
            'rule_id':   'R-IWT-01',
            'rule_name': 'INTL_WIRE_TRANSFER',
            'severity':  'HIGH',
            'check':     lambda r: r['wire_out_intl'] == 1,
            'desc':      'International wire INR {amount:.0f} to {country}: '
                         'cross-border layering  [FATF-RECS R.16]',
        },
    ],
    'tbml': [
        {
            'rule_id':   'R-TBM-01',
            'rule_name': 'ROUND_AMOUNT_INTL',
            'severity':  'HIGH',
            'check':     lambda r: r['is_round_100k'] == 1 and r['is_cross_border'] == 1,
            'desc':      'Round INR {amount:.0f} to {country}: '
                         'TBML over/under-invoicing pattern  [FATF-TBML §2.2]',
        },
        {
            'rule_id':   'R-IWT-02',
            'rule_name': 'FATF_JURISDICTION_WIRE',
            'severity':  'HIGH',
            'check':     lambda r: r['is_cross_border'] == 1 and r['fatf_score'] > 0.50,
            'desc':      'Wire to/from {country} (FATF risk {fatf_score:.2f}): '
                         'high-risk jurisdiction  [FATF-RECS R.19]',
        },
    ],
    'clean': [],
    'multi': [],   # multi-label: triggers both structuring + rapid_movement rules
}

THRESHOLD_CHECKS = [
    {
        'id':    'CTR_STRUCTURING',
        'label': 'PMLA Rule 3: structuring band INR 900K-999K',
        'check': lambda r: r['is_below_threshold'] == 1,
    },
    {
        'id':    'CTR_BREACH',
        'label': 'PMLA Rule 3: CTR threshold breached (>= INR 10L)',
        'check': lambda r: r['amount'] >= 1_000_000,
    },
    {
        'id':    'FATF_BLACK_WIRE',
        'label': 'FATF-RECS R.19: wire to/from FATF blacklisted country',
        'check': lambda r: r['is_fatf_black'] == 1 and (r['is_wire_out'] == 1 or r['is_wire_in'] == 1),
    },
    {
        'id':    'FATF_GREY_RAPID',
        'label': 'FATF-RECS R.19: high-velocity txn with grey-list counterparty',
        'check': lambda r: r['is_fatf_grey'] == 1 and r['velocity_score'] > 0.75,
    },
    {
        'id':    'SWIFT_RAPID',
        'label': 'FATF-2005 §2.2: SWIFT wire within rapid timeframe (< 3.5h gap)',
        'check': lambda r: r['is_swift'] == 1 and r['log_time_gap_hrs'] < 3.5,
    },
    {
        'id':    'ROUND_INTL',
        'label': 'FATF-TBML §2.2: round-number international transaction',
        'check': lambda r: r['is_round_100k'] == 1 and r['is_cross_border'] == 1,
    },
    {
        'id':    'HIGH_VAL_RAPID',
        'label': 'High-value transaction with elevated velocity score',
        'check': lambda r: r['is_high_value_int'] == 1 and r['velocity_score'] > 0.75,
    },
]


# ══════════════════════════════════════════════════════════════════════════════
# STEP 8: INFERENCE FUNCTION
# ══════════════════════════════════════════════════════════════════════════════

def _build_feat_row(row, c_mean, c_std, c_tot, c_n, c_vel, c_cv, tgap, r0_cust):
    """Build the feature dict for a single transaction. Internal helper."""
    vs = float(np.clip(row['velocity_score'], 0, 1))
    return {
        'log_amount':         float(np.log1p(row['amount'])),
        'amt_vs_case_mean':   float(row['amount'] / (c_mean + 1)),
        'amt_case_zscore':    float((row['amount'] - c_mean) / (c_std + 1)),
        'amt_pct_of_case':    float(row['amount'] / (c_tot + 1)),
        'is_fatf_black':      int(row['counterparty_country'] in FATF_BLACK),
        'is_fatf_grey':       int(row['counterparty_country'] in FATF_GREY),
        'country_fatf_score': float(FATF_SCORE.get(row['counterparty_country'], 0.20)),
        'is_cross_border':    int(row['counterparty_country'] != 'IN'),
        'is_wire_out':        int(row['txn_type'] == 'WIRE_OUT'),
        'is_wire_in':         int(row['txn_type'] == 'WIRE_IN'),
        'is_internal':        int(row['txn_type'] == 'INTERNAL_TRANSFER'),
        'is_credit':          int(row['txn_type'] == 'CREDIT'),
        'is_swift':           int(row['channel'] == 'SWIFT'),
        'is_rtgs':            int(row['channel'] == 'RTGS'),
        'is_branch':          int(row['channel'] == 'BRANCH'),
        'wire_out_intl':      int(row['txn_type'] == 'WIRE_OUT' and row['counterparty_country'] != 'IN'),
        'wire_fatf_black':    int(row['txn_type'] == 'WIRE_OUT' and row['counterparty_country'] in FATF_BLACK),
        'log_time_gap_hrs':   float(np.log1p(tgap)),
        'is_offhours':        int(row['txn_date'].hour < 9 or row['txn_date'].hour > 18),
        'velocity_score':     vs,
        'vel_vs_case_mean':   vs / (c_vel + 0.001),
        'is_high_vel':        int(vs > 0.75),
        'is_below_threshold': int(900_000 <= row['amount'] < 1_000_000),
        'amt_near_10L':       float(np.clip(abs(row['amount'] - 950_000) / 50_001, 0, 1)),
        'is_round_100k':      int(row['amount'] % 100_000 < 1_000),
        'is_round_50k':       int(row['amount'] % 50_000  <   500),
        'is_high_value_int':  int(bool(row['is_high_value'])),
        'case_cv':            float(c_cv),
        'log_case_n':         float(np.log1p(c_n)),
        'risk_enc':           RISK_ENC.get(str(r0_cust.get('risk_rating', 'LOW')), 0),
        'prev_sar_flag':      int(int(r0_cust.get('previous_sar_count', 0)) > 0),
        # Internal fields used by rule extractor (not model features)
        '_amount':            float(row['amount']),
        '_tgap':              float(tgap),
        '_country':           str(row['counterparty_country']),
        '_fatf_score':        float(FATF_SCORE.get(row['counterparty_country'], 0.20)),
    }


def analyse_case(
    case_id:       str,
    txn_df:        pd.DataFrame,
    cust_df:       pd.DataFrame,
    acct_df:       pd.DataFrame,
    alrt_df:       pd.DataFrame,
    agent1_output: dict,
    model:         xgb.XGBClassifier   = model,
    scaler:        StandardScaler      = sc,
    label_encoder: LabelEncoder        = le,
    feature_names: list                = selected,
) -> dict:
    """
    Agent 3 inference function — typology classification + evidence extraction.
    """
    # ── INPUT VALIDATION ────────────────────────────────────────────────────
    if txn_df is None or len(txn_df) == 0:
        return {'case_id': case_id, 'error': 'No transactions provided', 'transactions': []}

    required_cols = {
        'txn_id','txn_date','txn_type','amount','currency',
        'counterparty_name','counterparty_account','counterparty_country',
        'channel','is_high_value','velocity_score',
    }
    missing = required_cols - set(txn_df.columns)
    if missing:
        return {'case_id': case_id, 'error': f'Missing columns: {missing}', 'transactions': []}

    # ── PREPARATION ─────────────────────────────────────────────────────────
    t = txn_df.copy()
    if not pd.api.types.is_datetime64_any_dtype(t['txn_date']):
        t['txn_date'] = pd.to_datetime(t['txn_date'])
    t = t.sort_values('txn_date').reset_index(drop=True)

    r0_cust = cust_df.iloc[0] if len(cust_df) > 0 else pd.Series(dtype=object)
    c_mean  = float(t['amount'].mean())
    c_std   = float(t['amount'].std() if len(t) > 1 else 0.0)
    c_tot   = float(t['amount'].sum())
    c_n     = len(t)
    c_vel   = float(t['velocity_score'].mean())
    c_cv    = c_std / (c_mean + 1)

    # ── BUILD FEATURES ───────────────────────────────────────────────────────
    raw_rows = []
    # FIX: use enumerate() for positional indexing instead of relying on
    #      iterrows() index `i`. Although reset_index(drop=True) above ensures
    #      0-based indices, enumerate() makes positional access explicit and safe.
    for pos, (_, row) in enumerate(t.iterrows()):
        prev_dates = t.loc[:pos - 1, 'txn_date'] if pos > 0 else pd.Series(dtype='datetime64[ns]')
        tgap = (row['txn_date'] - prev_dates.max()).total_seconds() / 3600 if len(prev_dates) > 0 else 99.0
        raw_rows.append(_build_feat_row(row, c_mean, c_std, c_tot, c_n, c_vel, c_cv, tgap, r0_cust))

    feat_df = pd.DataFrame(
        [{k: v for k, v in r.items() if not k.startswith('_')} for r in raw_rows]
    ).reindex(columns=feature_names, fill_value=0)

    X_inf  = scaler.transform(feat_df.values.astype(float))
    probas = model.predict_proba(X_inf)    # (n_txns, n_classes)
    preds  = model.predict(X_inf)          # (n_txns,)

    # ── PER-TRANSACTION ANALYSIS ─────────────────────────────────────────────
    txns_out = []
    buckets  = {}

    for pos, (_, row) in enumerate(t.iterrows()):
        r         = raw_rows[pos]
        pred_idx  = int(preds[pos])
        pred_type = label_encoder.inverse_transform([pred_idx])[0]
        conf      = float(probas[pos, pred_idx])

        anomaly_indicators = {
            'amt_case_zscore':     round(float(r['amt_case_zscore']), 3),
            'velocity_score':      round(float(r['velocity_score']), 3),
            'below_threshold_flag':int(r['is_below_threshold']),
            'round_amt_deviation': round(float(r['amt_near_10L']), 4),
            'fatf_risk_score':     round(float(r['country_fatf_score']), 3),
            'time_gap_hrs':        round(float(r['_tgap']), 2),
            'amt_pct_of_case':     round(float(r['amt_pct_of_case']), 4),
            'vel_vs_case_mean':    round(float(r['vel_vs_case_mean']), 3),
        }

        breach_ctx = {**r, 'amount': r['_amount']}
        threshold_breaches = [
            tc['label'] for tc in THRESHOLD_CHECKS if tc['check'](breach_ctx)
        ]

        flag_ctx = {
            **r,
            'amount':      r['_amount'],
            'country':     r['_country'],
            'fatf_score':  r['_fatf_score'],
            'time_gap_hrs':r['_tgap'],
        }
        typs_to_check = (
            ['structuring', 'rapid_movement'] if pred_type == 'multi' else [pred_type]
        )
        risk_flags = []
        for typ in typs_to_check:
            for fd in RISK_FLAGS.get(typ, []):
                try:   triggered = fd['check'](flag_ctx)
                except: triggered = False
                if triggered:
                    try:
                        desc = fd['desc'].format(
                            amount=r['_amount'], country=r['_country'],
                            velocity_score=r['velocity_score'],
                            case_cv=r['case_cv'], time_gap_hrs=r['_tgap'],
                            fatf_score=r['_fatf_score'],
                        )
                    except Exception:
                        desc = fd['desc']
                    risk_flags.append({
                        'rule_id':    fd['rule_id'],
                        'rule_name':  fd['rule_name'],
                        'severity':   fd['severity'],
                        'description':desc,
                    })

        txn_result = {
            'txn_id':               row['txn_id'],
            'txn_date':             str(pd.Timestamp(row['txn_date']).date()),
            'amount':               round(float(row['amount']), 2),
            'currency':             row['currency'],
            'txn_type':             row['txn_type'],
            'channel':              row['channel'],
            'counterparty_name':    row['counterparty_name'],
            'counterparty_country': row['counterparty_country'],
            'predicted_typology':   pred_type,
            'typology_confidence':  round(conf, 4),
            'typology_probabilities': {
                cls: round(float(probas[pos, j]), 4)
                for j, cls in enumerate(label_encoder.classes_)
            },
            'anomaly_indicators':   anomaly_indicators,
            'threshold_breaches':   threshold_breaches,
            'risk_flags':           risk_flags,
        }
        txns_out.append(txn_result)
        buckets.setdefault(pred_type, []).append(txn_result)

    # ── TYPOLOGY EVIDENCE BUNDLES ────────────────────────────────────────────
    typology_evidence = {}
    for typ, txns in buckets.items():
        all_rules    = list(set(f['rule_id'] for tx in txns for f in tx['risk_flags']))
        all_breaches = list(set(b for tx in txns for b in tx['threshold_breaches']))
        avg_conf     = float(np.mean([tx['typology_confidence'] for tx in txns]))
        fatf_exp     = any(tx['counterparty_country'] in FATF_BLACK | FATF_GREY for tx in txns)

        if typ == 'structuring':
            bc  = sum(1 for tx in txns if tx['anomaly_indicators']['below_threshold_flag'])
            key = {'n_below_threshold':   bc,
                   'pct_below_threshold': round(bc / max(len(txns), 1), 3),
                   'avg_amount':          round(np.mean([tx['amount'] for tx in txns]), 2),
                   'case_cv':             round(c_cv, 4)}

        elif typ == 'rapid_movement':
            hv  = [tx for tx in txns if tx['anomaly_indicators']['velocity_score'] > 0.75]
            key = {'n_high_velocity':   len(hv),
                   'avg_velocity':      round(np.mean([tx['anomaly_indicators']['velocity_score'] for tx in txns]), 3),
                   'avg_time_gap_hrs':  round(np.mean([tx['anomaly_indicators']['time_gap_hrs'] for tx in txns]), 2),
                   'pct_swift':         round(sum(1 for tx in txns if tx['channel'] == 'SWIFT') / max(len(txns), 1), 3)}

        elif typ == 'layering':
            key = {'n_internal':   sum(1 for tx in txns if tx['txn_type'] == 'INTERNAL_TRANSFER'),
                   'n_countries':  len(set(tx['counterparty_country'] for tx in txns)),
                   'pct_outbound': round(sum(1 for tx in txns if tx['txn_type'] in ['WIRE_OUT','DEBIT']) / max(len(txns), 1), 3)}

        elif typ == 'tbml':
            rc  = sum(1 for tx in txns if tx['anomaly_indicators']['round_amt_deviation'] < 0.01)
            key = {'n_round_amounts':  rc,
                   'pct_round':        round(rc / max(len(txns), 1), 3),
                   'avg_fatf_score':   round(np.mean([tx['anomaly_indicators']['fatf_risk_score'] for tx in txns]), 3),
                   'countries':        sorted(set(tx['counterparty_country'] for tx in txns if tx['counterparty_country'] != 'IN'))}
        else:
            key = {}

        typology_evidence[typ] = {
            'n_transactions':           len(txns),
            'total_amount':             round(sum(tx['amount'] for tx in txns), 2),
            'txn_ids':                  [tx['txn_id'] for tx in txns],
            'avg_typology_confidence':  round(avg_conf, 4),
            'threshold_breaches':       all_breaches,
            'rule_ids_triggered':       all_rules,
            'has_fatf_exposure':        fatf_exp,
            'key_metrics':              key,
        }

    # ── CASE SUMMARY ─────────────────────────────────────────────────────────
    flagged   = [tx for tx in txns_out if tx['risk_flags'] or tx['threshold_breaches']]
    all_rules = sorted(set(f['rule_id'] for tx in txns_out for f in tx['risk_flags']))
    primary   = max(buckets.keys(), key=lambda t2: len(buckets[t2]), default='clean')

    return {
        'case_id':              case_id,
        'agent1_typologies':    [t['typology'] for t in agent1_output.get('typologies', [])],
        'predicted_typology':   primary,
        'typology_probabilities': {
            cls: round(float(np.mean([tx['typology_probabilities'].get(cls, 0) for tx in txns_out])), 4)
            for cls in label_encoder.classes_
        },
        'transactions':         txns_out,
        'typology_evidence':    typology_evidence,
        'case_summary': {
            'total_transactions':    len(txns_out),
            'flagged_transactions':  len(flagged),
            'pct_flagged':           round(len(flagged) / max(len(txns_out), 1) * 100, 1),
            'primary_typology':      primary,
            'total_flagged_amount':  round(sum(tx['amount'] for tx in flagged), 2),
            'has_fatf_exposure':     any(tx['counterparty_country'] in FATF_BLACK | FATF_GREY for tx in txns_out),
            'has_regulatory_breach': len(flagged) > 0,
            'rules_triggered':       all_rules,
            'typologies_detected':   list(buckets.keys()),
        },
    }


# ── DEMO INFERENCE ─────────────────────────────────────────────────────────
print(f"\n{'='*65}")
print("STEP 8: Inference demo  (3 cases, one per typology)")
print("="*65)

DCOLS = ['txn_id','account_id','case_id','txn_date','txn_type','amount','currency',
         'counterparty_name','counterparty_account','counterparty_country',
         'channel','is_high_value','velocity_score']

demos = [
    ('CASE-2026-0061', 'structuring'),
    ('CASE-2026-0086', 'rapid_movement'),
    ('CASE-2026-0121', 'tbml'),
]
for demo_case, true_typ in demos:
    dt  = txn[txn['case_id'] == demo_case][DCOLS].copy()
    da  = acct[acct['account_id'].isin(dt['account_id'])].head(1)
    dc  = cust[cust['customer_id'].isin(da['customer_id'])].head(1)
    dal = alrt[alrt['case_id'] == demo_case].copy()
    a1  = {'sar_worthy': True, 'confidence': 0.92,
           'typologies': [{'typology': true_typ, 'confidence': 0.87}]}

    r = analyse_case(demo_case, dt, dc, da, dal, a1)

    print(f"\n  Case: {demo_case}  (true: {true_typ}  →  predicted: {r['predicted_typology']})")
    print(f"  Typology probs : {r['typology_probabilities']}")
    print(f"  Case summary   : total={r['case_summary']['total_transactions']}  "
          f"flagged={r['case_summary']['flagged_transactions']}  "
          f"rules={r['case_summary']['rules_triggered']}")
    for typ, ev in r['typology_evidence'].items():
        if typ != 'clean':
            print(f"  Evidence [{typ}]: "
                  f"{ev['n_transactions']} txns  INR {ev['total_amount']:,.0f}  "
                  f"rules={ev['rule_ids_triggered']}  key={ev['key_metrics']}")
    print(f"  Transactions (top 2):")
    print(f"    {'TXN':<14} {'Type':<16} {'Amount':>12} {'CC':>4} "
          f"{'Pred':<16} {'Conf':>5}  Flags")
    print(f"    {'-'*80}")
    for tx in r['transactions'][:2]:
        flags = '; '.join(f"{f['rule_id']}:{f['severity']}" for f in tx['risk_flags']) or 'none'
        print(f"    {tx['txn_id']:<14} {tx['txn_type']:<16} "
              f"{tx['amount']:>12,.0f} {tx['counterparty_country']:>4} "
              f"{tx['predicted_typology']:<16} {tx['typology_confidence']:>5.3f}  {flags}")


# ── SAVE ARTEFACTS ─────────────────────────────────────────────────────────
joblib.dump(
    {
        'model':              model,
        'scaler':             sc,
        'label_encoder':      le,
        'selected_features':  selected,
        'all_features':       ALL_FEATURES,
        'label_classes':      LABEL_CLASSES,
        'fatf_black':         list(FATF_BLACK),
        'fatf_grey':          list(FATF_GREY),
        'fatf_score':         FATF_SCORE,
        'mi_threshold':       MI_THRESHOLD,
        'optuna_best_params': best_params,
        'risk_flags_meta': {
            k: [{'rule_id':f['rule_id'],'rule_name':f['rule_name'],'severity':f['severity']}
                for f in v]
            for k, v in RISK_FLAGS.items()
        },
    },
    'agent3/agent3_model.pkl',
)

metrics_out = {
    'model_performance': {
        'test_macro_f1':    round(macro_f1, 4),
        'test_weighted_f1': round(weighted_f1, 4),
        'balanced_accuracy':round(bal_acc, 4),
        'best_xgb_round':   int(model.best_iteration + 1),
        'note': (
            'F1=1.0 is expected on this synthetic dataset. The generation script '
            'creates hard typology boundaries with zero feature overlap. '
            'The value of Agent 3 is the structured evidence extraction output '
            '(anomaly_indicators, threshold_breaches, risk_flags), '
            'not the discriminability of this synthetic benchmark.'
        ),
    },
    'feature_selection': {
        'mi_threshold':   MI_THRESHOLD,
        'n_all_features': len(ALL_FEATURES),
        'n_selected':     len(selected),
        'selected':       selected,
        'dropped':        dropped,
    },
    'optuna': {
        'n_trials':    N_TRIALS,
        'objective':   'val_set_macro_f1',
        'best_val_f1': round(best_val_f1, 4),
        'best_params': best_params,
        'note':        'early_stopping_rounds in XGBClassifier constructor (XGBoost >= 2.1)',
    },
    'data': {
        'n_transactions':    len(txn),
        'n_cases':           txn['case_id'].nunique(),
        'class_distribution':txn['true_typology'].value_counts().to_dict(),
        'train_cases':       len(c_tr),
        'val_cases':         len(c_vl),
        'test_cases':        len(c_te),
    },
}
with open('agent3/agent3_metrics.json', 'w') as f:
    json.dump(metrics_out, f, indent=2, default=str)

print(f"\n{'='*65}")
print("SAVED")
print(f"  agent3/agent3_model.pkl              ({os.path.getsize('agent3/agent3_model.pkl')//1024} KB)")
print(f"  agent3/agent3_metrics.json")
print(f"  agent3/agent3_feature_importance.csv")
print(f"  agent3/agent3_mi_scores.csv")
print(f"  agent3/optuna_study.json             ({N_TRIALS} trial results)")
print(f"\n  Macro F1={macro_f1:.4f}  Weighted F1={weighted_f1:.4f}  BalAcc={bal_acc:.4f}")
print(f"  Optuna best val F1={best_val_f1:.4f}")
print("="*65)
