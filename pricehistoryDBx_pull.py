#!/usr/bin/env python3
"""
Price History Database Pull Script
Pulls OHLCV data from yfinance and maintains a synchronized SQLite database
based on tickers.json configuration file.
"""

import json
import sqlite3
import os
import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta
import logging
from typing import Dict, List, Tuple, Set
import time

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('pricehistoryDBx_pull.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class PriceHistoryDBPipeline:
    def __init__(self, tickers_file: str = 'tickers.json', db_file: str = 'pricehistorydb.db'):
        self.tickers_file = tickers_file
        self.db_file = db_file
        self.conn = None

    def load_tickers_config(self) -> Dict:
        """Load tickers configuration from JSON file."""
        try:
            with open(self.tickers_file, 'r') as f:
                return json.load(f)
        except FileNotFoundError:
            logger.error(f"Tickers file {self.tickers_file} not found!")
            raise
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON in {self.tickers_file}: {e}")
            raise

    def connect_db(self):
        """Connect to SQLite database."""
        self.conn = sqlite3.connect(self.db_file)
        self.conn.execute("PRAGMA foreign_keys = ON")
        return self.conn

    def close_db(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()

    def create_database_schema(self, tickers_config: Dict):
        """Create initial database schema based on tickers configuration."""
        logger.info("Creating database schema...")

        cursor = self.conn.cursor()

        # Create sectors table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS sectors (
                sector_id INTEGER PRIMARY KEY AUTOINCREMENT,
                sector_name TEXT UNIQUE NOT NULL
            )
        ''')

        # Create industries table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS industries (
                industry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                industry_name TEXT NOT NULL,
                sector_id INTEGER NOT NULL,
                FOREIGN KEY (sector_id) REFERENCES sectors(sector_id) ON DELETE CASCADE,
                UNIQUE(industry_name, sector_id)
            )
        ''')

        # Create tickers table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS tickers (
                ticker_id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                full_name TEXT NOT NULL,
                industry_id INTEGER NOT NULL,
                last_updated DATE,
                FOREIGN KEY (industry_id) REFERENCES industries(industry_id) ON DELETE CASCADE,
                UNIQUE(symbol, industry_id)
            )
        ''')

        # Create OHLCV data table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS ohlcv (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker_id INTEGER NOT NULL,
                date DATE NOT NULL,
                open_price DECIMAL(10, 2) NOT NULL,
                high_price DECIMAL(10, 2) NOT NULL,
                low_price DECIMAL(10, 2) NOT NULL,
                close_price DECIMAL(10, 2) NOT NULL,
                volume INTEGER NOT NULL,
                FOREIGN KEY (ticker_id) REFERENCES tickers(ticker_id) ON DELETE CASCADE,
                UNIQUE(ticker_id, date)
            )
        ''')

        # Create indices for better performance
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ohlcv_ticker_date ON ohlcv(ticker_id, date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_tickers_symbol ON tickers(symbol)')

        self.conn.commit()
        logger.info("Database schema created successfully")

    def get_current_schema(self) -> Dict:
        """Get current database schema structure."""
        cursor = self.conn.cursor()

        # Get all sectors, industries, and tickers
        query = '''
            SELECT s.sector_name, i.industry_name, t.symbol, t.full_name
            FROM sectors s
            JOIN industries i ON s.sector_id = i.sector_id
            JOIN tickers t ON i.industry_id = t.industry_id
            ORDER BY s.sector_name, i.industry_name, t.symbol
        '''

        cursor.execute(query)
        results = cursor.fetchall()

        schema = {}
        for sector, industry, symbol, full_name in results:
            if sector not in schema:
                schema[sector] = {}
            if industry not in schema[sector]:
                schema[sector][industry] = []
            schema[sector][industry].append({
                'symbol': symbol,
                'full_name': full_name
            })

        return schema

    def synchronize_schema(self, tickers_config: Dict):
        """Synchronize database schema with tickers configuration."""
        logger.info("Synchronizing database schema with tickers configuration...")

        current_schema = self.get_current_schema()
        cursor = self.conn.cursor()

        # Get sets for comparison
        config_sectors = set(tickers_config.keys())
        current_sectors = set(current_schema.keys())

        # Remove sectors not in config
        sectors_to_remove = current_sectors - config_sectors
        for sector in sectors_to_remove:
            logger.info(f"Removing sector: {sector}")
            cursor.execute("DELETE FROM sectors WHERE sector_name = ?", (sector,))

        # Process each sector in config
        for sector_name, industries in tickers_config.items():
            # Ensure sector exists
            cursor.execute("INSERT OR IGNORE INTO sectors (sector_name) VALUES (?)", (sector_name,))
            cursor.execute("SELECT sector_id FROM sectors WHERE sector_name = ?", (sector_name,))
            sector_id = cursor.fetchone()[0]

            current_industries = set(current_schema.get(sector_name, {}).keys())
            config_industries = set(industries.keys())

            # Remove industries not in config
            industries_to_remove = current_industries - config_industries
            for industry in industries_to_remove:
                logger.info(f"Removing industry: {sector_name}/{industry}")
                cursor.execute('''
                    DELETE FROM industries 
                    WHERE industry_name = ? AND sector_id = ?
                ''', (industry, sector_id))

            # Process each industry
            for industry_name, tickers_list in industries.items():
                # Ensure industry exists
                cursor.execute('''
                    INSERT OR IGNORE INTO industries (industry_name, sector_id) 
                    VALUES (?, ?)
                ''', (industry_name, sector_id))
                cursor.execute('''
                    SELECT industry_id FROM industries 
                    WHERE industry_name = ? AND sector_id = ?
                ''', (industry_name, sector_id))
                industry_id = cursor.fetchone()[0]

                current_tickers = set()
                if sector_name in current_schema and industry_name in current_schema[sector_name]:
                    current_tickers = {t['symbol'] for t in current_schema[sector_name][industry_name]}

                config_tickers = {t['symbol'] for t in tickers_list}

                # Remove tickers not in config
                tickers_to_remove = current_tickers - config_tickers
                for ticker in tickers_to_remove:
                    logger.info(f"Removing ticker: {ticker}")
                    cursor.execute('''
                        DELETE FROM tickers 
                        WHERE symbol = ? AND industry_id = ?
                    ''', (ticker, industry_id))

                # Add or update tickers
                for ticker_info in tickers_list:
                    cursor.execute('''
                        INSERT OR REPLACE INTO tickers (symbol, full_name, industry_id)
                        VALUES (?, ?, ?)
                    ''', (ticker_info['symbol'], ticker_info['full_name'], industry_id))

        self.conn.commit()
        logger.info("Schema synchronization completed")

    def get_ticker_last_date(self, ticker_id: int) -> str:
        """Get the last date for which we have data for a ticker."""
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT MAX(date) FROM ohlcv WHERE ticker_id = ?
        ''', (ticker_id,))
        result = cursor.fetchone()
        return result[0] if result[0] else None

    def fetch_price_data(self, symbol: str, start_date: str = None, end_date: str = None) -> pd.DataFrame:
        """Fetch price data from yfinance."""
        try:
            ticker = yf.Ticker(symbol)

            if start_date and end_date:
                data = ticker.history(start=start_date, end=end_date)
            elif start_date:
                data = ticker.history(start=start_date)
            else:
                data = ticker.history(period="max")

            if data.empty:
                logger.warning(f"No data found for {symbol}")
                return pd.DataFrame()

            # Clean and format data
            data = data.round(2)  # Round to 2 decimal places
            data = data.drop(columns=['Dividends', 'Stock Splits'], errors='ignore')
            data.reset_index(inplace=True)
            data['Date'] = data['Date'].dt.strftime('%Y-%m-%d')

            return data
        except Exception as e:
            logger.error(f"Error fetching data for {symbol}: {e}")
            return pd.DataFrame()

    def insert_ohlcv_data(self, ticker_id: int, data: pd.DataFrame):
        """Insert OHLCV data into database."""
        if data.empty:
            return

        cursor = self.conn.cursor()

        for _, row in data.iterrows():
            cursor.execute('''
                INSERT OR REPLACE INTO ohlcv 
                (ticker_id, date, open_price, high_price, low_price, close_price, volume)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (
                ticker_id,
                row['Date'],
                round(row['Open'], 2),
                round(row['High'], 2),
                round(row['Low'], 2),
                round(row['Close'], 2),
                int(row['Volume'])
            ))

        # Update last_updated in tickers table
        cursor.execute('''
            UPDATE tickers SET last_updated = ? WHERE ticker_id = ?
        ''', (datetime.now().strftime('%Y-%m-%d'), ticker_id))

        self.conn.commit()

    def process_tickers(self):
        """Process all tickers to ensure data is up to date."""
        cursor = self.conn.cursor()

        # Get all tickers
        cursor.execute('''
            SELECT t.ticker_id, t.symbol, t.full_name, s.sector_name, i.industry_name
            FROM tickers t
            JOIN industries i ON t.industry_id = i.industry_id
            JOIN sectors s ON i.sector_id = s.sector_id
        ''')

        tickers = cursor.fetchall()
        total_tickers = len(tickers)

        logger.info(f"Processing {total_tickers} tickers...")

        for idx, (ticker_id, symbol, full_name, sector, industry) in enumerate(tickers, 1):
            logger.info(f"Processing {idx}/{total_tickers}: {symbol} ({sector}/{industry})")

            last_date = self.get_ticker_last_date(ticker_id)
            today = datetime.now().strftime('%Y-%m-%d')

            if last_date is None:
                # No data exists, fetch all historical data
                logger.info(f"Fetching full history for {symbol}")
                data = self.fetch_price_data(symbol)
                if not data.empty:
                    self.insert_ohlcv_data(ticker_id, data)
                    logger.info(f"Inserted {len(data)} records for {symbol}")
            else:
                # Check if we need to update
                last_date_obj = datetime.strptime(last_date, '%Y-%m-%d')
                today_obj = datetime.strptime(today, '%Y-%m-%d')

                if last_date_obj < today_obj:
                    # Fetch missing data
                    start_date = (last_date_obj + timedelta(days=1)).strftime('%Y-%m-%d')
                    logger.info(f"Fetching data from {start_date} for {symbol}")
                    data = self.fetch_price_data(symbol, start_date=start_date)
                    if not data.empty:
                        self.insert_ohlcv_data(ticker_id, data)
                        logger.info(f"Updated {len(data)} records for {symbol}")
                else:
                    logger.info(f"{symbol} is up to date")

            # Small delay to avoid rate limiting
            time.sleep(0.1)

    def run_pipeline(self):
        """Run the complete data pipeline."""
        logger.info("Starting Price History Database Pipeline...")

        try:
            # Load tickers configuration
            tickers_config = self.load_tickers_config()
            logger.info(f"Loaded configuration for {len(tickers_config)} sectors")

            # Connect to database
            self.connect_db()

            # Check if database exists and create schema if needed
            if not os.path.exists(self.db_file) or os.path.getsize(self.db_file) == 0:
                logger.info("Creating new database...")
                self.create_database_schema(tickers_config)
            else:
                logger.info("Database exists, checking schema...")

            # Synchronize schema with configuration
            self.synchronize_schema(tickers_config)

            # Process all tickers
            self.process_tickers()

            logger.info("Pipeline completed successfully!")

        except Exception as e:
            logger.error(f"Pipeline failed: {e}")
            raise
        finally:
            self.close_db()


def main():
    """Main entry point."""
    pipeline = PriceHistoryDBPipeline()
    pipeline.run_pipeline()


if __name__ == "__main__":
    main()