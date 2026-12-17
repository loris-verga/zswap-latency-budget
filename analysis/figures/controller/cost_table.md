| app          |   a |   b |   no limit | fixed 70 %   | best fixed     |   best fixed cost | controller   | controller cost   |
|:-------------|----:|----:|-----------:|:-------------|:---------------|------------------:|:-------------|:------------------|
| memcached    |   1 |   3 |          1 | 0.944        | fixed 45 %     |             0.887 | T = 5%       | 0.908             |
| memcached    |   1 |   1 |          1 | 0.863        | fixed 45 %     |             0.741 | T = 10%      | 0.779             |
| memcached    |   3 |   1 |          1 | 0.782        | fixed 45 %     |             0.596 | T = 25%      | 0.608             |
| DuckDB       |   1 |   3 |          1 | 0.973        | fixed 75 %     |             0.949 | T = 5%       | 0.984             |
| DuckDB       |   1 |   1 |          1 | 0.903        | fixed 75 %     |             0.9   | T = 10%      | 0.917             |
| DuckDB       |   3 |   1 |          1 | 0.834        | fixed 70 %     |             0.834 | T = 25%      | 0.847             |
| GAP PageRank |   1 |   3 |          1 | —            | fixed no limit |             1     | T = 5%       | 1.108             |
| GAP PageRank |   1 |   1 |          1 | —            | fixed no limit |             1     | T = 10%      | 1.069             |
| GAP PageRank |   3 |   1 |          1 | —            | fixed no limit |             1     | T = 25%      | 1.006             |
| phased       |   1 |   3 |          1 | —            | fixed no limit |             1     | T = 5%       | —                 |
| phased       |   1 |   1 |          1 | —            | fixed no limit |             1     | T = 10%      | 0.962             |
| phased       |   3 |   1 |          1 | —            | fixed no limit |             1     | T = 25%      | —                 |
| skewed       |   1 |   3 |          1 | —            | fixed no limit |             1     | T = 5%       | —                 |
| skewed       |   1 |   1 |          1 | —            | fixed no limit |             1     | T = 10%      | 0.977             |
| skewed       |   3 |   1 |          1 | —            | fixed no limit |             1     | T = 25%      | —                 |
