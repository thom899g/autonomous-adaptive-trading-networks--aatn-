"""
Configuration management system with environment-aware settings and Firebase sync
Handles dynamic configuration updates from the ecosystem
"""
import os
import json
import logging
from typing import Dict, Any, Optional, Union
from pathlib import Path
from dataclasses import dataclass, asdict
import yaml
from dotenv import load_dotenv
import firebase_admin
from firebase_admin import firestore, credentials

# Initialize logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

@dataclass
class TradingConfig:
    """Core trading configuration with validation"""
    risk_per_trade: float = 0.02  # 2% risk per trade
    max_portfolio_risk: float = 0.15  # 15% max portfolio risk
    min_confidence_threshold: float = 0.65  # Minimum confidence for execution
    max_position_size_usd: float = 10000.0
    trading_enabled: bool = True
    paper_trading: bool = True
    exchange: str = "binance"
    symbols: list = None
    
    def __post_init__(self):
        if self.symbols is None:
            self.symbols = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
        self._validate()
    
    def _validate(self):
        if not 0 < self.risk_per_trade <= 0.1:
            raise ValueError("risk_per_trade must be between 0 and 0.1")
        if not 0 < self.min_confidence_threshold <= 1.0:
            raise ValueError("confidence_threshold must be between 0 and 1")

@dataclass
class FirebaseConfig:
    """Firebase configuration with fallback to local storage"""
    project_id: str = os.getenv("FIREBASE_PROJECT_ID", "aatn-system")
    credentials_path: str = os.getenv("FIREBASE_CREDENTIALS_PATH", "./firebase_credentials.json")
    collection_name: str = "aatn_state"
    sync_interval: int = 30  # seconds
    enabled: bool = True
    
    def __post_init__(self):
        if self.enabled and not Path(self.credentials_path).exists():
            logger.warning(f"Firebase credentials not found at {self.credentials_path}")
            logger.info("Falling back to local state management")
            self.enabled = False

class ConfigManager:
    """Dynamic configuration manager with Firebase integration"""
    
    def __init__(self, config_path: str = "./config"):
        self.config_path = Path(config_path)
        self.config_path.mkdir(exist_ok=True)
        
        self.trading_config = TradingConfig()
        self.firebase_config = FirebaseConfig()
        self._firestore_client = None
        self._local_state = {}
        
        # Initialize Firebase if configured
        self._init_firebase()
        
        # Load or create default config
        self.load_or_create_config()
    
    def _init_firebase(self) -> None:
        """Initialize Firebase connection with error handling"""
        if not self.firebase_config.enabled:
            logger.info("Firebase disabled, using local state management")
            return
        
        try:
            if not firebase_admin._apps:
                cred = credentials.Certificate(self.firebase_config.credentials_path)
                firebase_admin.initialize_app(cred, {
                    'projectId': self.firebase_config.project_id
                })
            self._firestore_client = firestore.client()
            logger.info("Firebase initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize Firebase: {e}")
            self.firebase_config.enabled = False
    
    def load_or_create_config(self) -> None:
        """Load configuration from file or create default"""
        config_file = self.config_path / "system_config.yaml"
        
        if config_file.exists():
            try:
                with open(config_file, 'r') as f:
                    config_data = yaml.safe_load(f)
                    if config_data:
                        self._update_from_dict(config_data)
                logger.info(f"Loaded configuration from {config_file}")
            except Exception as e:
                logger.error(f"Failed to load config: {e}. Using defaults.")
        else:
            self.save_config()
            logger.info(f"Created default configuration at {config_file}")
    
    def save_config(self) -> None:
        """Save configuration to file and Firebase"""
        config_data = {
            'trading_config': asdict(self.trading_config),
            'firebase_config': asdict(self.firebase_config),
            'metadata': {
                'version': '1.0.0',
                'updated_at': str(os.path.getmtime(__file__))
            }
        }
        
        # Save locally
        config_file = self.config_path / "system_config.yaml"
        with open(config_file, 'w') as f:
            yaml.dump(config_data, f, default_flow_style=False)
        
        # Sync to Firebase if enabled
        if self.firebase_config.enabled and self._firestore_client:
            try:
                doc_ref = self._firestore_client.collection(
                    self.firebase_config.collection_name
                ).document('system_config')
                doc_ref.set(config_data)
                logger.info("Configuration synced to Firebase")
            except Exception as e:
                logger.error(f"Failed to sync config to Firebase: {e}")
    
    def _update_from_dict(self, config_dict: Dict[str, Any]) -> None:
        """Update configuration from dictionary"""
        if 'trading_config' in config_dict:
            for key, value in config_dict['trading_config'].items():
                if hasattr(self.trading_config, key):
                    setattr(self.trading_config, key, value)
        
        if 'firebase_config' in config_dict:
            for key, value in config_dict['firebase_config