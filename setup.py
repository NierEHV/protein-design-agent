from __future__ import annotations
"""Setup configuration for the Protein Design Agent."""

from setuptools import find_packages, setup

with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="protein-design-agent",
    version="0.1.0",
    description="AI-driven computational protein design agent based on David Baker Lab's standardized workflow",
    long_description=long_description,
    long_description_content_type="text/markdown",
    author="Protein Design Agent Team",
    url="https://github.com/example/protein-design-agent",
    packages=find_packages(include=["protein_design", "protein_design.*"]),
    package_data={
        "protein_design.config": ["templates/*.yaml"],
        "protein_design.memory": ["*.md"],
    },
    install_requires=[
        "pyyaml>=6.0",
        "click>=8.0",
        "numpy>=1.24",
        "biopython>=1.80",
    ],
    extras_require={
        "web": ["fastapi>=0.100", "uvicorn>=0.23"],
        "llm": ["openai>=1.0"],
        "gpu": ["torch>=2.0", "cupy-cuda11x"],
        "all": [
            "fastapi>=0.100",
            "uvicorn>=0.23",
            "openai>=1.0",
            "torch>=2.0",
            "pymol-open-source>=2.5",
        ],
    },
    entry_points={
        "console_scripts": [
            "protein-design=protein_design.cli:main",
        ],
    },
    python_requires=">=3.8",
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Science/Research",
        "Topic :: Scientific/Engineering :: Bio-Informatics",
        "Topic :: Scientific/Engineering :: Artificial Intelligence",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "License :: OSI Approved :: MIT License",
    ],
)
