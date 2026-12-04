"""Simulation engine: execution model, portfolio accounting, risk management and bar processing.

The same ``TradingCore`` drives both the live (replay) paper-trading simulator and the
backtester, so that both produce identical results for identical inputs.
"""
